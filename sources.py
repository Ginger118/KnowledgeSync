import io
import json
import re
import zipfile
from pathlib import Path

from core import CAST_MARKER, digest, input_packet, store, timestamp


def lines(path):
    with path.open("rb") as stream:
        while raw := stream.readline():
            if raw.strip():
                try:
                    yield json.loads(raw)
                except ValueError:
                    if not raw.endswith(b"\n") and not stream.peek(1):
                        return  # The writer has not finished its final line.
                    raise


def plain(parts):
    return "\n".join(p["text"] for p in parts if isinstance(p, dict)
                     and p.get("type") in {"text", "Text", "input_text", "output_text"}
                     and isinstance(p.get("text"), str))


def codex(db, path, since):
    events = lines(path)
    first = next(events, {})
    meta = first.get("payload", {})
    if first.get("type") != "session_meta":
        raise ValueError("缺少 Codex 会话头")
    if isinstance(meta.get("source"), dict) or meta.get("thread_source") not in (None, "user", "chatgpt_handoff"):
        return
    if re.search(r"/cast-jobs/[a-f0-9]{12}/workspace(?:/|$)",str(meta.get("cwd","")).replace(chr(92),"/")):
        return
    thread = meta.get("id") or meta["session_id"]
    title = None
    old_number = 0
    for event in events:
        if event.get("type") != "event_msg":
            continue
        p = event.get("payload") or {}
        item = p.get("item") or {}
        if p.get("type") == "item_completed" and item.get("type") in ("UserMessage", "AgentMessage"):
            role = "user" if item["type"] == "UserMessage" else "assistant"
            if role == "assistant" and item.get("phase") not in (None, "final_answer"):
                continue
            body = plain(item.get("content", []))
            mid = item.get("id")
        elif p.get("type") in ("user_message", "agent_message"):
            # Older Codex emitted legacy events. Prefer modern completed UI items when present.
            role = "user" if p["type"] == "user_message" else "assistant"
            if role == "assistant" and p.get("phase") not in (None, "final_answer"):
                continue
            body, mid = p.get("message", ""), None
        else:
            continue
        if not isinstance(body, str) or not body.strip():
            continue
        # Generated scaffolding sometimes also occupies a user-role event.
        if body.lstrip().startswith(("<environment_context>", "<permissions", "<subagent_", "<turn_aborted>",
                                      "<send_user_message_question_reply>", "# AGENTS.md instructions", "<external_codex_")):
            continue
        if role == "user" and title is None:
            title = body.strip().splitlines()[0][:65]
        old_number += 1
        yield (role, body, mid or f"legacy-{old_number}", event["timestamp"], thread, title, bool(item))


def ingest_codex(db, path, since):
    events = list(codex(db, path, since))
    if any(role=="user" and CAST_MARKER in body for role,body,*_ in events):
        return
    # Recent versions emit both event shapes for one turn. Pair equal message occurrences
    # and keep legacy-only content when a session spans a Codex upgrade.
    from collections import Counter
    paired = Counter((row[0],row[1]) for row in events if row[-1])
    for role, body, mid, at, thread, title, modern in events:
        if not modern and paired[(role,body)]:
            paired[(role,body)] -= 1
            continue
        store(db, "Codex", thread, mid, at, role, title, body, since)


def gemini_local(db, path, since):
    thread = path.parents[2].name
    title = None
    # Check provenance before writing even the first visible message.
    if any(e.get("type")=="USER_INPUT" and CAST_MARKER in str(e.get("content","")) for e in lines(path)):
        return
    for e in lines(path):
        kind = e.get("type")
        body = e.get("content")
        if not isinstance(body, str) or not body.strip():
            continue
        if kind == "USER_INPUT":
            request = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", body, re.S)
            if not request or "<SUBAGENT" in request[1]:
                continue
            body = request[1].strip()
            title = title or (body.splitlines() or ["Gemini"])[0][:65]
            role = "user"
        elif kind == "PLANNER_RESPONSE" and not e.get("tool_calls"):
            role = "assistant"
        else:
            continue
        store(db, "Gemini", thread, str(e["step_index"]), e["created_at"], role, title, body, since)


def chatgpt_export(db, data, since):
    if not isinstance(data, list):
        raise ValueError("不支持的 ChatGPT 导出格式")
    for conv in data:
        mapping, node = conv["mapping"], conv.get("current_node")
        if not node and mapping:
            raise ValueError("ChatGPT 导出缺少当前分支")
        branch, seen = [], set()
        while node:
            if node in seen or node not in mapping:
                raise ValueError("ChatGPT 对话分支不完整")
            seen.add(node)
            item = mapping[node]
            branch.append(item)
            node = item.get("parent")
        for item in reversed(branch):
            m = item.get("message") or {}
            meta = m.get("metadata") or {}
            role = (m.get("author") or {}).get("role")
            if role not in ("user", "assistant") or meta.get("is_visually_hidden_from_conversation") or m.get("recipient") not in (None, "all") or m.get("channel") in ("analysis","commentary"):
                continue
            c = m.get("content") or {}
            if c.get("content_type") not in ("text", "multimodal_text"):
                continue
            text = "\n".join(p for p in c.get("parts", []) if isinstance(p, str))
            if text.strip():
                store(db, "ChatGPT", conv.get("conversation_id") or conv["id"], m.get("id") or item["id"],
                      m.get("create_time") or conv["create_time"], role, conv.get("title"), text, since)


EXPORT_NAME = re.compile(r"conversations(?:[-_]?\d+)?\.json$", re.I)


def export_conversations(binary):
    """Read one conversation at a time, including when the archive is compressed."""
    decoder=json.JSONDecoder()
    with io.TextIOWrapper(binary,encoding="utf-8-sig") as stream:
        buf=""
        def next_token():
            nonlocal buf
            while not buf.lstrip():
                buf=stream.read(65536)
                if not buf:
                    raise ValueError("ChatGPT 导出意外结束")
            buf=buf.lstrip()
            return buf[0]
        if next_token()!="[":
            raise ValueError("ChatGPT 导出必须是 JSON 数组")
        buf=buf[1:]
        if next_token()!="]":
            while True:
                if next_token()!="{":
                    raise ValueError("ChatGPT 对话格式无效")
                while True:
                    try:
                        conv,end=decoder.raw_decode(buf)
                        break
                    except json.JSONDecodeError:
                        more=stream.read(max(65536,len(buf)))
                        if not more:
                            raise
                        buf+=more
                buf=buf[end:]
                yield conv
                token=next_token()
                if token=="]":
                    break
                if token!=",":
                    raise ValueError("ChatGPT 对话分隔符无效")
                buf=buf[1:]
        if buf[1:].strip() or any(part.strip() for part in iter(lambda:stream.read(65536),"")):
            raise ValueError("ChatGPT 导出包含多余数据")


def exported_file(db, path, since):
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as bundle:
            found = [info for info in bundle.infolist() if EXPORT_NAME.fullmatch(Path(info.filename).name)]
            if not found:
                raise ValueError("该 ZIP 缺少 ChatGPT 对话 JSON")
            for item in found:
                with bundle.open(item) as f:
                    for conv in export_conversations(f):
                        chatgpt_export(db,[conv],since)
    else:
        with path.open("rb") as f:
            for conv in export_conversations(f):
                chatgpt_export(db,[conv],since)


def gemini_cli(db, path, since):
    data = json.loads(path.read_bytes())
    if any(m.get("type")=="user" and CAST_MARKER in str(m.get("content","")) for m in data["messages"]):
        return
    title = data.get("summary")
    for m in data["messages"]:
        if m.get("type") not in ("user", "gemini"):
            continue
        body = m.get("content")
        if isinstance(body,list):
            body = "\n".join(p["text"] for p in body if isinstance(p,dict) and isinstance(p.get("text"),str) and not p.get("thought"))
        if not body:
            continue
        if not title and m["type"]=="user":
            title = body.splitlines()[0][:65]
        store(db, "Gemini", data["sessionId"], m["id"], m["timestamp"], "user" if m["type"]=="user" else "assistant", title, body, since)


def scan(root, cfg, db):
    home = Path.home()
    found = []
    def add(paths, reader):
        found.extend((p,reader) for p in paths if p.is_file() and not p.is_symlink())
    for name in ["sessions","archived_sessions"]:
        add((home/".codex"/name).rglob("*.jsonl"), ingest_codex)
    add((home/".gemini/antigravity/brain").glob("*/.system_generated/logs/transcript.jsonl"),gemini_local)
    add((home/".gemini/tmp").glob("*/chats/session-*.json"),gemini_cli)
    downloads=home/"Downloads"
    if cfg.get("watch_chatgpt_downloads",True) and downloads.is_dir():
        for p in downloads.glob("conversations*.json"):
            if EXPORT_NAME.fullmatch(p.name):
                add([p],exported_file)
        for p in downloads.glob("*.zip"):
            if re.fullmatch(r"(?:[a-f0-9]{32,64}-\d{4}-\d{2}-\d{2}.*|(?:chatgpt|openai)[-_].*(?:export|data).*)\.zip",p.name,re.I):
                add([p],exported_file)
    for folder in [root/"inbox", *(Path(p).expanduser() for p in cfg.get("import_dirs", []))]:
        if not folder.is_dir():
            continue
        try:
            files=list(folder.iterdir())
        except OSError as exc:
            with db:
                db.execute("INSERT OR REPLACE INTO input_errors VALUES(?,?)",(str(folder),type(exc).__name__))
            continue
        with db:
            db.execute("DELETE FROM input_errors WHERE path=?",(str(folder),))
        for p in files:
            if not p.is_file() or p.is_symlink():
                continue
            if p.name.endswith(".kbsync.json"):
                add([p], lambda db,p,s: input_packet(db,json.loads(p.read_bytes()),s))
            elif EXPORT_NAME.fullmatch(p.name) or p.suffix.lower()==".zip":
                add([p], exported_file)
            elif p.suffix.lower() in (".md",".txt"):
                # Plain text intentionally placed in this Gemini inbox is one imported note.
                def note(db,p,s):
                    store(db,"Gemini","file-"+digest(str(p.resolve())), "document", timestamp(p.stat().st_mtime),
                          "assistant",p.stem,p.read_text(encoding="utf-8"),s)
                add([p],note)
    for p,reader in found:
        try:
            stat=p.stat()
            stamp=f"v2:{cfg['start_day']}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"
            old=db.execute("SELECT stamp FROM files WHERE path=?",(str(p),)).fetchone()
            if old and old[0]==stamp:
                continue
            with db:
                reader(db,p,cfg["start_day"])
                db.execute("INSERT OR REPLACE INTO files VALUES(?,?)",(str(p),stamp))
                db.execute("DELETE FROM input_errors WHERE path=?",(str(p),))
        except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,OverflowError) as exc:
            with db:
                db.execute("INSERT OR REPLACE INTO input_errors VALUES(?,?)",(str(p),type(exc).__name__))
    return len(found)
