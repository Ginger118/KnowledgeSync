import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from core import connect, input_packet, now, store
from install import agent_plist
from kbsync import dispatch, export_events, run, status
from sinks import Feishu, group_key, obsidian
from sources import exported_file, ingest_codex, gemini_local, scan


class Remote(Feishu):
    def __init__(self):
        super().__init__({"cli":"unused","parent":"parent","space":"space"})
        self.node=None
        self.blocks=[]
        self.fault=None
        self.writes=0
    def api(self, method,path,query=None,body=None):
        if self.fault=="offline":
            raise RuntimeError("飞书不可用")
        if path.startswith("wiki/"):
            if method=="GET":
                return {"items":[self.node] if self.node else [],"has_more":False}
            self.node={"obj_type":"docx","node_token":"node","obj_token":"doc","title":body["title"]}
            if self.fault=="lost_node":
                self.fault=None
                raise RuntimeError("lost receipt for node")
            return {"node":self.node}
        if method=="GET":
            return {"items":self.blocks,"has_more":False}
        self.blocks.extend(body["children"])
        self.writes+=1
        if self.fault=="lost_ack":
            self.fault=None
            raise RuntimeError("lost receipt for body")
        return {"children":body["children"]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.db=connect(self.root)
        self.cfg={"start_day":"2026-12-01","feishu":None,"vault":None,"import_dirs":[]}
        for folder in ("Obsidian","inbox"): (self.root/folder).mkdir()
        (self.root/"config.json").write_text(json.dumps(self.cfg))
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()
    def add(self, mid="m1", body="例子", day="01"):
        with self.db:
            store(self.db,"ChatGPT","t1",mid,"2026-12-"+day+"T01:00:00Z","user","示例",body,"2026-12-01")
    def counts(self):
        return self.db.execute("select count(*) from entries").fetchone()[0]
    def test_seven_days_offline_then_recover(self):
        remote=Remote()
        remote.fault="offline"
        sinks={"local":lambda db,g,r:obsidian(self.root,self.root/"Obsidian",g,r),remote.scope:remote.push}
        for day in range(1,8):
            self.add(f"m{day}",f"问答 {day}",f"{day:02}")
            dispatch(self.db,sinks,force=True)
        self.assertEqual(self.db.execute("select count(*) from done where sink='local'").fetchone()[0],7)
        self.assertEqual(self.db.execute("select count(*) from done where sink=?",(remote.scope,)).fetchone()[0],0)
        self.db.close()
        self.db=connect(self.root)
        remote.fault=None
        dispatch(self.db,sinks,force=True)
        dispatch(self.db,sinks,force=True)
        self.assertEqual(len(remote.blocks),7)
        self.assertEqual(self.db.execute("select count(*) from done").fetchone()[0],14)
    def test_ambiguous_ack_and_chunking(self):
        self.add(body="长文本"*5700)
        remote=Remote()
        for fault in ("lost_node","lost_ack",None,None):
            remote.fault=fault
            dispatch(self.db,{remote.scope:remote.push},True)
        self.assertEqual(len(remote.blocks),16)
        self.assertEqual(remote.writes,2)
        self.assertEqual(self.db.execute("select count(*) from done").fetchone()[0],1)
    def test_bad_input_isolated_then_repaired(self):
        (self.root/"inbox/bad.kbsync.json").write_text("{")
        (self.root/"inbox/note.md").write_text("内容")
        with patch("sources.Path.home",return_value=self.root):
            scan(self.root,self.cfg,self.db)
            self.assertEqual(self.counts(),1)
            self.assertEqual(self.db.execute("select count(*) from input_errors").fetchone()[0],1)
            p={"schema":1,"source":"Gemini","conversation_id":"t","messages":[{"id":"1","at":now(),"role":"user","text":"新"}]}
            (self.root/"inbox/bad.kbsync.json").write_text(json.dumps(p))
            scan(self.root,self.cfg,self.db)
            scan(self.root,self.cfg,self.db)
        self.assertEqual(self.counts(),2)
        self.assertEqual(self.db.execute("select count(*) from input_errors").fetchone()[0],0)
    def test_local_preserves_personal_edit_and_recovers_lost_receipt(self):
        self.add()
        sink={"local":lambda db,g,r:obsidian(self.root,self.root/"Obsidian",g,r)}
        dispatch(self.db,sink)
        f=next((self.root/"Obsidian").rglob("*.md"))
        with f.open("a") as out: out.write("\n我的手记\n")
        with self.db: self.db.execute("delete from done")
        self.add(mid="m2",body="继续")
        dispatch(self.db,sink)
        self.assertEqual(f.read_text().count("> 例子"),1)
        self.assertIn("我的手记",f.read_text())
        self.assertIn("我的手记",next((self.root/"backups").rglob("*.md")).read_text())
    def test_overlap_idempotency_and_version(self):
        self.add()
        self.add()
        self.add(body="修改后")
        self.assertEqual(self.counts(),2)
    def test_chatgpt_active_branch_and_hidden_filter(self):
        def msg(i,parent,role,text,hidden=False):
            return {"id":i,"parent":parent,"message":{"id":i,"author":{"role":role},"content":{"content_type":"text","parts":[text]},
                    "metadata":{"is_visually_hidden_from_conversation":hidden},"create_time":1796500000}}
        conv={"id":"chat","current_node":"answer","mapping":{"user":msg("user",None,"user","公开提问"),"old":msg("old","user","assistant","其他分支"),
              "sys":msg("sys","user","user","私有脚手架",True),"answer":msg("answer","sys","assistant","答复")}}
        archive=self.root/"export.zip"
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("history/conversations-001.json",json.dumps([conv]))
            z.writestr("profile.json","{}")
        exported_file(self.db,archive,"2020")
        self.assertEqual([x[0] for x in self.db.execute("select body from entries order by seq")],["公开提问","答复"])
    def test_codex_visible_events_only(self):
        def event(item):
            return {"type":"event_msg","timestamp":now(),"payload":{"type":"item_completed","item":item}}
        meta={"type":"session_meta","payload":{"id":"c","thread_source":"user"}}
        user={"type":"UserMessage","id":"u","content":[{"type":"text","text":"提问"}]}
        answer={"type":"AgentMessage","id":"a","content":[{"type":"Text","text":"答复"}],"phase":"final_answer"}
        events=[meta,event(user),event(dict(answer,phase="commentary")),event({"type":"Reasoning"}),event(answer)]
        events.append({"type":"event_msg","timestamp":now(),"payload":{"type":"user_message","message":"提问"}})
        f=self.root/"rollout.jsonl"
        f.write_text("\n".join(map(json.dumps,events))+"\n"+'{"partial":')
        ingest_codex(self.db,f,"2020")
        self.assertEqual(self.counts(),2)
        events[0]["payload"]["source"]={"subagent":"internal"}
        events[0]["payload"]["id"]="another"
        f.write_text("\n".join(map(json.dumps,events)))
        ingest_codex(self.db,f,"2020")
        self.assertEqual(self.counts(),2)
    def test_gemini_plaintext_only(self):
        f=self.root/"brain"/"t"/".system_generated"/"logs"/"transcript.jsonl"
        f.parent.mkdir(parents=True)
        records=[{"type":"USER_INPUT","content":"<USER_REQUEST>问题</USER_REQUEST><ADDITIONAL_METADATA>extra</ADDITIONAL_METADATA>"},
                 {"type":"PLANNER_RESPONSE","content":"回答","thinking":"private"},{"type":"GENERIC","content":"tool output"}]
        f.write_text("\n".join(json.dumps(dict(e,created_at=now(),step_index=i)) for i,e in enumerate(records)))
        gemini_local(self.db,f,"2020")
        self.assertEqual([x[0] for x in self.db.execute("select body from entries order by seq")],["问题","回答"])
    def test_native_protocol_survives_replay(self):
        event={"schema":1,"source":"ChatGPT","conversation_id":"c","messages":[{"id":"1","at":now(),"role":"user","text":"示例"}]}
        data=json.dumps(event).encode()
        for _ in range(2):
            out=subprocess.check_output([sys.executable,str(APP/"native.py"),str(self.root)],input=struct.pack("=I",len(data))+data)
            self.assertEqual(len(out)-4,struct.unpack("=I",out[:4])[0])
            self.assertTrue(json.loads(out[4:])["ok"])
        self.assertEqual(self.counts(),1)
    def test_launch_agent_configuration(self):
        options=plistlib.loads(plistlib.dumps(agent_plist(APP,self.root,sys.executable)))
        self.assertEqual(options["StartInterval"],300)
        self.assertTrue(options["RunAtLoad"])
        self.assertEqual(options["ProgramArguments"][-2:],["sync","--native"])
    def test_backoff_survives_restart(self):
        self.add()
        calls=[]
        def fail(*args):
            calls.append(1)
            raise RuntimeError("offline")
        dispatch(self.db,{"remote":fail})
        self.db.close()
        self.db=connect(self.root)
        dispatch(self.db,{"remote":fail})
        self.assertEqual(len(calls),1)
    def test_cursor_export(self):
        self.add(mid="a")
        self.add(mid="b")
        first=list(export_events(self.db,0,1))[0]
        rest=list(export_events(self.db,first["seq"],20,"ChatGPT"))
        self.assertEqual([r["message_id"] for r in rest],["b"])
        self.assertEqual(list(export_events(self.db,0,1,"Gemini")),[])
    def test_pagination(self):
        f=Remote()
        answers=[{"items":[1],"has_more":True,"page_token":"x"},{"items":[2],"has_more":False}]
        with patch.object(f,"api",side_effect=answers) as api:
            self.assertEqual(list(f.pages("path",{"page_size":1})),[1,2])
            self.assertEqual(api.call_args.args[2]["page_token"],"x")


if __name__=="__main__":
    unittest.main()
