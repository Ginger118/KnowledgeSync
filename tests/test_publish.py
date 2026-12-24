import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import connect, input_packet
from publish import (Conflict, Docs, add_command, load_sections, note_section,
                     parse_doc, publish, target, xml_for)

URL = "https://example.feishu.cn/wiki/Example"
AT = "2026-01-01T18:30:00Z"
PACKET = {"schema": 1, "source": "ChatGPT", "conversation_id": "sample", "title": "例子",
          "messages": [{"id": "u", "at": AT, "role": "user", "text": "甲 & 乙"},
                       {"id": "a", "at": AT, "role": "assistant", "text": "<source/>\n回答"}]}


class FakeDocs:
    url = URL

    def __init__(self):
        self.text = '<title id="a">测试</title><p>保留</p>'
        self.rev = 2
        self.writes = []

    def read(self):
        return self.rev, parse_doc(self.text)

    def append(self, rev, sections):
        if self.rev != rev:
            raise RuntimeError("version")
        self.writes.append(xml_for(sections))
        self.rev += 1
        self.text += self.writes[-1]


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = FakeDocs()
        self.packet = self.root / "chat.json"
        self.packet.write_text(json.dumps(PACKET))
        self.sections = self.load("--packet", self.packet)

    def load(self, *options):
        parser = argparse.ArgumentParser()
        add_command(parser.add_subparsers())
        args = parser.parse_args(["publish", "--doc", URL, *map(str, options)])
        return load_sections(args, self.root)

    def apply(self, sections=None):
        return publish(sections or self.sections, URL, docs=self.doc, expected_title="测试", apply=True)

    def test_preview_and_read_only_check(self):
        out = publish(self.sections, URL)
        self.assertEqual(out["status"], "preview")
        self.assertIn("2026-01-02 02:30", out["xml"])
        self.assertIn("甲 &amp; 乙", out["xml"])
        self.assertIn("&lt;source/&gt;<br/>回答", out["xml"])
        self.assertEqual(publish(self.sections, URL, docs=self.doc)["pending"], 2)
        self.assertEqual(self.doc.writes, [])
        self.assertFalse((self.root/"queue.sqlite3").exists())

    def test_append_incrementally_then_retry(self):
        self.assertEqual(self.apply(self.sections[:1])["status"], "verified")
        self.assertEqual(self.apply()["revision"], 4)
        self.assertEqual(self.apply()["status"], "unchanged")
        self.assertEqual(len(self.doc.writes), 2)
        self.assertEqual(self.doc.text.count("甲"), 1)
        self.assertIn("保留", self.doc.text)

    def test_receipt_lost_after_commit(self):
        append = self.doc.append
        def lost(*args):
            append(*args)
            raise subprocess.TimeoutExpired("cli", 90)
        self.doc.append = lost
        self.assertEqual(self.apply()["status"], "verified")
        self.assertEqual(self.apply()["status"], "unchanged")
        self.assertEqual(len(self.doc.writes), 1)

    def test_changed_remote_or_partial_write(self):
        self.apply()
        self.doc.text = self.doc.text.replace("回答", "人工修改")
        with self.assertRaises(Conflict):
            self.apply()
        self.doc.text = self.doc.text.rsplit("<p>", 1)[0]
        with self.assertRaises(Conflict):
            self.apply()
        self.assertEqual(len(self.doc.writes), 1)

    def test_duplicate_markers(self):
        self.apply()
        self.doc.text += self.doc.writes[0]
        with self.assertRaises(Conflict):
            self.apply()

    def test_wrong_title_or_target(self):
        for url in ["http://demo.feishu.cn/wiki/Ab", "https://demo.feishu.cn.evil/wiki/A",
                    "https://example.feishu.cn/docx/abc/extra", "https://a@b.feishu.cn/wiki/A"]:
            with self.assertRaises(ValueError):
                target(url)
        self.assertEqual(target(URL + "?from=copy#anchor"), URL)
        for name in [None, "其他"]:
            with self.assertRaises((ValueError, Conflict)):
                publish(self.sections, URL, docs=self.doc, expected_title=name, apply=True)
        self.assertFalse(self.doc.writes)

    def test_unchanged_revision_cannot_verify(self):
        self.doc.append = lambda rev, sections: None
        with self.assertRaises(Conflict):
            self.apply()

    def test_markdown_and_reserved_marker(self):
        section = note_section("# 手册\n## 例子\n```sh\ncat <file\n```\n| a | b |\n| --- | --- |", "key")
        self.assertEqual(section.blocks, (("h2", "例子"), ("pre", "cat <file"), ("p", "a　｜　b")))
        self.apply([section])
        with self.assertRaises(Conflict):
            self.apply([note_section("改动", "key")])
        with self.assertRaises(ValueError):
            self.apply([note_section("〔KS-123〕")])

    def test_single_thread_without_dispatch(self):
        db = connect(self.root)
        with db:
            input_packet(db, PACKET, "2020-01-01")
            input_packet(db, dict(PACKET, conversation_id="second"), "2020-01-01")
        db.close()
        self.assertEqual(self.load("--thread", "sample", "--source", "ChatGPT"), self.sections)
        with self.assertRaises(ValueError):
            self.load("--thread", "sample")

    def test_cli_uses_stdin_and_pinned_revision(self):
        docs = Docs("cli", URL)
        with patch("publish.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, '{"ok":true,"data":{}}', "")
            docs.append(7, self.sections)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--revision-id")+1], "7")
            self.assertEqual(cmd[cmd.index("--command")+1], "append")
            self.assertEqual(cmd[cmd.index("--as")+1], "user")
            self.assertNotIn("回答", str(cmd))
            self.assertIn("回答", run.call_args.kwargs["input"])

    def test_storage_error_does_not_expose_cli_output(self):
        with patch("publish.subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "keychain PRIVATE")):
            with self.assertRaisesRegex(RuntimeError, "授权存储") as caught:
                Docs("cli", URL).read()
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_codex_selected_log(self):
        rows = [{"type": "session_meta", "payload": {"id": "sample", "source": "cli"}},
                {"type": "event_msg", "timestamp": AT, "payload": {"type": "user_message", "message": "问题"}},
                {"type": "event_msg", "timestamp": AT, "payload": {"type": "agent_message", "phase": "commentary", "message": "进展"}}]
        path = self.root/"sample.jsonl"
        path.write_text("".join(json.dumps(x)+"\n" for x in rows))
        selected = self.load("--codex", path)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].blocks, (("p", "问题"),))
        compressed = path.with_suffix(".jsonl.zst")
        try:
            from compression import zstd
        except ImportError:
            with self.assertRaisesRegex(ValueError, "3.14"):
                self.load("--codex", compressed)
        else:
            compressed.write_bytes(zstd.compress(path.read_bytes()))
            self.assertEqual(self.load("--codex", compressed), selected)
