import argparse
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import collaborate
import creative
from core import connect

def png(compressed):
    def chunk(kind, body):
        return struct.pack(">I",len(body))+kind+body+struct.pack(">I",zlib.crc32(kind+body))
    header=struct.pack(">IIBBBBB",1,1,8,2,0,0,0)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+chunk(b"IDAT",compressed)+chunk(b"IEND",b"")


class CreativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=connect(self.root)
        self.addCleanup(self.db.close)
        self.parser=argparse.ArgumentParser()
        collaborate.add_commands(self.parser.add_subparsers(dest="cmd"))
        self.config=self.root/"cast-config.json"
        self.env=patch.dict(os.environ,{"AGENT_CAST_CONFIG":str(self.config),
            "AGENT_CAST_RETRY_COOLDOWN":"0","CODEX_HOME":str(self.root/"personal")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def command(self, *args):
        return collaborate.command(self.root,self.db,self.parser.parse_args(["cast",*args]))

    def test_image_uses_gemini_and_requires_a_real_png(self):
        with patch.object(creative,"has_agy",return_value=True):
            job,=self.command("run","image","draw a bookmark")
        self.assertEqual((job["status"],job["member"]),("handoff","gemini-desktop"))
        self.assertIn("draw a bookmark",Path(job["brief"]).read_text(encoding="utf-8"))
        dest=Path(job["workspace"])/"result.png"
        for data in (b"image complete",png(b"invalid stream"),png(zlib.compress(b"")),b""):
            dest.write_bytes(data)
            with self.assertRaises(ValueError):
                self.command("collect",job["id"])
            self.assertEqual(self.command("show",job["id"])["status"],"handoff")
        dest.write_bytes(png(zlib.compress(bytes(4))))
        item=self.command("collect",job["id"])
        self.assertEqual(item["status"],"draft")
        self.assertEqual((dest.parent.parent/item["artifact"]).read_bytes(),dest.read_bytes())
        self.assertEqual(self.db.execute("select count(*) from entries").fetchone()[0],0)
        self.command("accept",job["id"])
        self.command("accept",job["id"])
        rows=list(self.db.execute("select body from entries"))
        self.assertEqual(len(rows),1)
        self.assertIn("1 × 1",rows[0][0])
        self.assertIn("deliverables/result.png",rows[0][0])

    def test_design_handoff_recovers_after_client_did_not_open(self):
        with patch.object(creative,"open_client",return_value=False):
            job,=self.command("run","design","reader interface","--open")
        self.assertFalse(job["opened"])
        self.assertEqual(job["member"],"antigravity-desktop")
        self.assertIn("design.md",Path(job["brief"]).read_text(encoding="utf-8"))
        returned=self.root/"design notes.md"
        returned.write_text("Keyboard navigation and focus order verified.",encoding="utf-8")
        self.assertEqual(self.command("collect",job["id"],"--file",str(returned))["status"],"draft")

    def test_native_antigravity_writes_files_and_text_alone_fails(self):
        stub=self.root/"agy_fixture.py"
        stub.write_text("""from pathlib import Path
import sys,json
args=sys.argv
prompt=args[args.index('-p')+1]
assert 'KnowledgeSync collaboration' in prompt
if 'design.md' in prompt:
    Path('design.md').write_text('Keyboard and focus notes.',encoding='utf-8')
    Path('index.html').write_text('<title>Demo</title>',encoding='utf-8')
print(json.dumps({'response':'fixture reply','conversation_id':'fixture-session'}))
""",encoding="utf-8")
        member={"kind":"agy","cmd":[sys.executable,str(stub)],"label":"Antigravity","short":"Gemini"}
        self.config.write_text(json.dumps({"members":{"antigravity":member},"scenes":{},"tested":{}}))
        design,=self.command("run","design","Keyboard navigation","--me","none")
        self.assertEqual(design["status"],"draft",design.get("error"))
        self.assertTrue((Path(design["workspace"])/"index.html").is_file())
        self.assertEqual(design["artifact"],"deliverables/design.md")
        image,=self.command("run","image","create a cover","--to","antigravity","--me","none")
        self.assertEqual(image["status"],"failed")
        self.assertIn("result.png",image["error"])
        self.assertIsNone(image["artifact"])
        folder=collaborate.directory(self.root,image["id"])
        (folder/"workspace/result.png").write_bytes(b"prior work")
        with self.assertRaises(ValueError):
            self.command("retry",image["id"])
        self.assertEqual(next((folder/"previous-outputs").rglob("result.png")).read_bytes(),b"prior work")

    def test_personal_skill_install_preserves_edits(self):
        target=creative.install_skill()
        self.assertEqual(creative.install_skill(),target)
        self.assertIn("Nano Banana",target.read_text(encoding="utf-8"))
        target.write_text("personal edits",encoding="utf-8")
        with self.assertRaises(ValueError):
            creative.install_skill()
        self.assertEqual(target.read_text(encoding="utf-8"),"personal edits")
