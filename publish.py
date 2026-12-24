"""Targeted, append-only Feishu delivery. Never run the background queue here."""
from __future__ import annotations

import html
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from core import SOURCES, config, connect, digest, input_packet, lock
from sources import ingest_codex
from sinks import LABELS


class Conflict(RuntimeError):
    """Existing content or destination is ambiguous. Don't write."""


@dataclass(frozen=True)
class Section:
    key: str
    heading: str
    blocks: tuple[tuple[str, str], ...]

    @property
    def marker(self):
        return "〔KS-" + digest(self.key)[:20] + "〕"

    def content(self):
        return (("h1", self.heading + " " + self.marker), *self.blocks)


def target(url):
    u = urlsplit(url)
    if (u.scheme != "https" or not re.fullmatch(r"[a-zA-Z0-9-]+\.(feishu\.cn|larksuite\.com)", u.netloc)
            or not re.fullmatch(r"/(wiki|docx)/[a-zA-Z0-9]+/?", u.path)):
        raise ValueError("请提供飞书 wiki 或 docx 的 HTTPS 页面链接")
    return "https://" + u.netloc + u.path.rstrip("/")


def clean(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("不接受空白内容")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
        raise ValueError("正文含非法 XML 字符")
    return value.replace("\r\n", "\n").replace("\r", "\n")


def chat_sections(rows):
    result = []
    for row in rows:
        key = json.dumps([row["source"], row["thread"], row["mid"]], ensure_ascii=False)
        name = " ".join(row["title"].split())[:80]
        heading = f'{name} · {row["source"]} · {LABELS[row["role"]]} · {row["at"][:16].replace("T"," ")}'
        body = clean(row["body"])
        result.append(Section(key, clean(heading), tuple(
            ("p", body[i:i+1100]) for i in range(0, len(body), 1100))))
    return result


def note_section(text, key=None):
    """Small literal Markdown subset. Never interpret attachments or embedded XML."""
    text = clean(text).strip()
    blocks = []
    heading = "笔记"
    code = None
    for n, line in enumerate(text.splitlines()):
        if code is not None:
            if line.strip() == "```":
                if code:
                    blocks.append(("pre", "\n".join(code)))
                code = None
            else:
                code.append(line)
        elif line.startswith("```"):
            code = []
        elif line.startswith("# ") and n == 0:
            heading = line[2:].strip()
        elif re.match(r"^#{1,6} ", line):
            blocks.append(("h2", line.lstrip("# ").strip()))
        elif line.startswith("|") and line.endswith("|"):
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line[1:-1])]
            if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                blocks.append(("p", "　｜　".join(cells)))
        elif line.strip():
            blocks.append(("p", line))
    if code is not None or not blocks or any(not body.strip() for _, body in blocks):
        raise ValueError("请检查笔记正文和代码围栏")
    return Section("note:" + (key or digest(text)), clean(heading), tuple(blocks))


def load_sections(args, root):
    if args.key is not None and (args.markdown is None or not args.key.strip()):
        raise ValueError("--key 仅接受笔记的非空业务标识")
    if any(v == "" for v in (args.markdown, args.packet, args.thread, args.codex)):
        raise ValueError("请指定非空的输入")
    if args.markdown or args.packet:
        path = args.markdown or args.packet
        data = (sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()).decode("utf-8-sig")
        if args.markdown:
            return [note_section(data, args.key)]
    if args.thread is not None:
        if not args.source:
            raise ValueError("--thread 需要 --source")
        uri = (root / "queue.sqlite3").as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True)
        try:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM entries WHERE source=? AND thread=? ORDER BY at,seq",
                              (args.source, args.thread))
            return chat_sections(rows)
        finally:
            db.close()
    # Reuse input validation and stable IDs without enrolling these events in any route.
    with tempfile.TemporaryDirectory() as tmp:
        db = connect(Path(tmp))
        try:
            if args.packet:
                packet = json.loads(data)
                if not isinstance(packet, dict) or not isinstance(packet.get("messages"), list):
                    raise ValueError("需要 schema=1 消息包")
                for m in packet["messages"]:
                    if not isinstance(m, dict) or not isinstance(m.get("at"), str):
                        raise ValueError("每条消息需要带时区的时间")
                    clean(m.get("text"))
                input_packet(db, packet, "0001-01-01")
            else:
                path = Path(args.codex)
                if path.name.endswith(".jsonl.zst"):
                    try:
                        from compression import zstd
                    except ImportError:
                        raise ValueError("读取 .jsonl.zst 需要带 compression.zstd 的 Python 3.14+")
                    expanded = Path(tmp) / "session.jsonl"
                    try:
                        with zstd.open(path, "rb") as stream, expanded.open("wb") as out:
                            while chunk := stream.read(1024 * 1024):
                                if out.tell() + len(chunk) > 128 * 1024 * 1024:
                                    raise ValueError("解压后超过 128 MiB，请先拆分会话")
                                out.write(chunk)
                    except (EOFError, zstd.ZstdError) as exc:
                        raise ValueError("会话压缩文件不完整") from exc
                    path = expanded
                ingest_codex(db, path, "0001-01-01")
            return chat_sections(db.execute("SELECT * FROM entries ORDER BY at,seq"))
        finally:
            db.close()


def xml_for(sections):
    parts = []
    for section in sections:
        for tag, text in section.content():
            value = html.escape(text, quote=False).replace("\n", "<br/>")
            if tag == "pre":
                value = "<code>" + value + "</code>"
            parts.append(f"<{tag}>{value}</{tag}>")
    return "".join(parts)


def parse_doc(text):
    # The CLI returns a sequence of top-level DocxXML blocks, not one XML document.
    root = ET.fromstring("<root>" + text + "</root>")
    for br in root.iter("br"):
        br.text = "\n"
    return [(e.tag, "".join(e.itertext())) for e in root]


def missing(sections, blocks):
    todo = []
    for section in sections:
        marker = section.marker
        hits = [i for i, (_, text) in enumerate(blocks) if marker in text]
        if not hits:
            # A marker may have been removed by hand. Avoid duplicating an
            # entire existing section in that case.
            if any(tag == "h1" and text == section.heading
                   and tuple(blocks[i+1:i+1+len(section.blocks)]) == section.blocks
                   for i, (tag, text) in enumerate(blocks)):
                raise Conflict("已有同名同内容段落但缺少标识，请核对")
            todo.append(section)
            continue
        start = hits[0]
        wanted = section.content()
        if len(hits) != 1 or tuple(blocks[start:start+len(wanted)]) != wanted:
            raise Conflict("同一标识的正文有修改、重复或缺失，已停止")
    return todo


class Docs:
    def __init__(self, cli, url):
        self.cli, self.url = cli, target(url)

    def call(self, action, *args, body=None):
        cmd = [self.cli, "docs", action, "--as", "user", "--doc", self.url,
               "--doc-format", "xml", "--format", "json", *args]
        reply = subprocess.run(cmd, input=body, capture_output=True, encoding="utf-8",
                               errors="replace", timeout=90)
        try:
            data = json.loads(reply.stdout)
        except ValueError:
            data = {}
        if reply.returncode or not isinstance(data, dict) or data.get("ok") is not True:
            detail = (reply.stderr + reply.stdout).lower()
            if "keychain" in detail or "storage is not writable" in detail:
                raise RuntimeError("飞书授权存储不可写，请检查当前进程的访问权限")
            if "dns" in detail or "no such host" in detail:
                raise RuntimeError("无法解析飞书服务域名")
            raise RuntimeError("飞书请求未确认，请检查授权、文档权限和版本并重新核对")
        return data["data"]

    def read(self):
        doc = self.call("+fetch", "--scope", "full")["document"]
        rev = doc["revision_id"]
        if type(rev) is not int or rev < 1:
            raise Conflict("缺少有效文档版本")
        return rev, parse_doc(doc["content"])

    def append(self, revision, sections):
        self.call("+update", "--command", "append", "--revision-id", str(revision),
                  "--content", "-", body=xml_for(sections))


def publish(sections, url, *, docs=None, expected_title=None, apply=False):
    url = target(url)
    if not sections or len(set(s.marker for s in sections)) != len(sections):
        raise ValueError("没有可导入的消息，或消息标识重复且内容不同")
    contents = [block for s in sections for block in s.content()]
    if len(contents) > 500 or len(xml_for(sections).encode()) > 256000:
        raise ValueError("超过单次 500 块或 256000 字节限制，请分批导入")
    if any("〔KS-" in text for s in sections for _, text in (("title", s.heading), *s.blocks)):
        raise ValueError("正文含保留的归档标记")
    receipt = {"url": url, "sections": len(sections), "blocks": len(contents)}
    if docs is None:
        if apply:
            raise ValueError("写入需要飞书配置")
        return dict(receipt, status="preview", xml=xml_for(sections))
    if docs.url != url or (apply and not expected_title):
        raise ValueError("写入前请指定正确的链接与 --expect-title")
    def read():
        revision, blocks = docs.read()
        if not blocks or blocks[0][0] != "title":
            raise Conflict("目标缺少标题")
        if expected_title and blocks[0][1] != expected_title:
            raise Conflict("实际文档标题与预期不符")
        return revision, blocks
    rev, before = read()
    todo = missing(sections, before)
    result = dict(receipt, title=before[0][1], revision=rev, pending=len(todo))
    if not todo:
        return dict(result, status="unchanged")
    if not apply:
        return dict(result, status="ready")
    write_error = None
    try:
        docs.append(rev, todo)
    except (RuntimeError, subprocess.TimeoutExpired, KeyError, TypeError) as exc:
        # A lost response is not a reason to retry a write blindly.
        write_error = exc
    new_rev, after = read()
    if new_rev <= rev or missing(sections, after):
        if write_error is not None:
            raise write_error
        raise Conflict("未确认全部内容送达，请先 --check，勿盲目重复写入")
    return dict(result, status="verified", revision=new_rev, pending=0)


def add_command(sub):
    p = sub.add_parser("publish", help="只向指定的飞书页面追加选定内容，默认离线预览")
    inputs = p.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--packet", help="schema=1 JSON 文件或 -")
    inputs.add_argument("--markdown", help="Markdown 笔记文件或 -")
    inputs.add_argument("--thread", help="只读本地队列的 conversation_id")
    inputs.add_argument("--codex", help="指定单个 Codex .jsonl 或 .jsonl.zst")
    p.add_argument("--source", choices=sorted(SOURCES | {"协作"}))
    p.add_argument("--doc", required=True)
    p.add_argument("--expect-title")
    p.add_argument("--key", help="笔记的稳定标识，默认用内容摘要")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读核对远端")
    mode.add_argument("--apply", action="store_true", help="按文档版本追加并回读")


def main(root, args):
    try:
        url = target(args.doc)
        if args.source and not args.thread:
            raise ValueError("--source 只用于 --thread")
        sections = load_sections(args, root)
        if args.apply or args.check:
            cfg = config(root)[1].get("feishu") or {}
            if not cfg.get("cli"):
                raise ValueError("请先在同步设置中连接飞书")
            docs = Docs(cfg["cli"], url)
            with (lock(root) if args.apply else nullcontext()):
                result = publish(sections, url, docs=docs, expected_title=args.expect_title, apply=args.apply)
        else:
            result = publish(sections, url)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, RuntimeError, OSError, TypeError, ET.ParseError, sqlite3.Error,
            KeyError, OverflowError, subprocess.TimeoutExpired) as exc:
        msg = str(exc) if type(exc) in (RuntimeError, Conflict, ValueError) else type(exc).__name__
        print(json.dumps({"status": "error", "error": msg}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
