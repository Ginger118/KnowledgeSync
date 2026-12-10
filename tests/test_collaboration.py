import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
import collaborate as collab
from core import CAST_MARKER, connect, now
from kbsync import sinks_for, dispatch
from sources import gemini_cli, gemini_local, ingest_codex

# Real upstream process + local executable fixture, without contacting a model.
FIXTURE="""#!/usr/bin/env python3
from pathlib import Path
import json,sys,re
args=sys.argv[1:]
prompt=sys.stdin.read()
assert "[KnowledgeSync collaboration " in prompt
if "FIXTURE_FAIL" in prompt:
    print("service unavailable",file=sys.stderr)
    sys.exit(2)
target=Path(args[args.index("-o")+1])
target.write_text("received "+("followup" if "resume" in args else "original"))
print("sandbox: workspace-write",file=sys.stderr)
for a in args:
    if a.startswith("model_reasoning_effort="):print("reasoning effort:",json.loads(a.split("=",1)[1]),file=sys.stderr)
print("session id: fixture-session",file=sys.stderr)
"""

class CastTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.db=connect(self.root)
        fixture=self.root/"fixture"
        fixture.write_text(FIXTURE)
        fixture.chmod(0o700)
        member={"kind":"codex","cmd":[sys.executable,str(fixture)],"label":"Local test","short":"Local"}
        cfg=self.root/"cast.json"
        cfg.write_text(json.dumps({"members":{"one":member,"two":member},"tested":{},"scenes":{}}))
        self.env=patch.dict(os.environ,{"AGENT_CAST_CONFIG":str(cfg),"AGENT_CAST_RETRY_COOLDOWN":"0"})
        self.env.start()
    def tearDown(self):
        self.env.stop()
        self.db.close()
        self.temp.cleanup()
    def create(self,scene="ask",question="test",member="one",files=()):
        return collab.create(self.root,scene,question,member,None,"none",([],files),"batch")
    def test_dispatch_then_resume_and_accept_once(self):
        folder=self.create("review","review supplied audit.patch",files=[("audit.patch","diff --git example")])
        self.assertEqual(collab.execute(self.root,folder)["answer"],"received original")
        self.assertEqual(self.db.execute("SELECT count(*) FROM entries").fetchone()[0],0)
        self.assertEqual(collab.execute(self.root,folder,"recheck")["answer"],"received followup")
        with self.assertRaisesRegex(ValueError,"两轮"):
            collab.execute(self.root,folder,"again")
        file=self.root/"edited.md"
        file.write_text("verified conclusion")
        collab.accept(self.root,self.db,folder,file)
        collab.accept(self.root,self.db,folder,file)
        rows=list(self.db.execute("select * from entries"))
        self.assertEqual(len(rows),1)
        self.assertIn("verified conclusion",rows[0]["body"])
        self.assertNotIn("received followup",rows[0]["body"])
        (self.root/"Obsidian").mkdir()
        dispatch(self.db,sinks_for(self.root,{}))
        self.assertEqual(len(list((self.root/"Obsidian").rglob("*.md"))),1)
    def test_two_independent_workspaces(self):
        from argparse import Namespace
        result=collab.command(self.root,self.db,Namespace(action="run",scene="plan",question="independent goals",
             to=["one","two"],entry=[],file=[],model=None,me="none"))
        self.assertEqual([x["status"] for x in result],["draft","draft"])
        self.assertEqual(result[0]["batch"],result[1]["batch"])
        self.assertNotEqual(result[0]["workspace"],result[1]["workspace"])
        for x in result:
            folder=collab.directory(self.root,x["id"])
            self.assertNotIn("received original",(folder/"current.txt").read_text())
            self.assertTrue((folder/"answer.md").exists())
    def test_failed_run_unpublishable(self):
        folder=self.create(question="FIXTURE_FAIL")
        with self.assertRaises(ValueError):collab.execute(self.root,folder)
        self.assertEqual(collab.load_job(folder)["status"],"failed")
        with self.assertRaises(ValueError):collab.accept(self.root,self.db,folder,None)
    def test_provider_session_ingestion_does_not_archive_drafts(self):
        stamp=now()
        casetext=CAST_MARKER+"aa11bb22cc33] hello"
        logs=self.root/"t/.system_generated/logs"
        logs.mkdir(parents=True)
        gf=logs/"transcript.jsonl"
        gf.write_text("\n".join(json.dumps(e) for e in [
            {"type":"USER_INPUT","content":"<USER_REQUEST>"+casetext+"</USER_REQUEST>","created_at":stamp,"step_index":1},
            {"type":"PLANNER_RESPONSE","content":"draft","created_at":stamp,"step_index":2}]))
        gemini_local(self.db,gf,"")
        cli=self.root/"gemini.json"
        cli.write_text(json.dumps({"messages":[{"type":"user","content":[{"text":casetext}]}]}))
        gemini_cli(self.db,cli,"")
        cod=self.root/"session.jsonl"
        cod.write_text("\n".join(json.dumps(e) for e in [
            {"type":"session_meta","payload":{"id":"c","cwd":str(self.root/"cast-jobs/aa11bb22cc33/workspace")}},
            {"type":"event_msg","timestamp":stamp,"payload":{"type":"agent_message","message":"draft"}}]))
        ingest_codex(self.db,cod,"")
        self.assertEqual(self.db.execute("select count(*) from entries").fetchone()[0],0)
