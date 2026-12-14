import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from core import atomic, config, connect, digest
from kbsync import initialize, run
import peers
from settings_ui import action_result, render, revision, update


class DeviceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name).resolve()
        self.share=self.tmp/"网盘"
        self.share.mkdir()
        self.store=self.share/"KnowledgeSync-v1"
        self.a=self.tmp/"Mac"
        self.b=self.tmp/"ThinkBook"
        for root in (self.a,self.b):
            initialize(root)
            self.note(root).parent.mkdir(parents=True)
            self.enable(root,self.share)
        self.x,self.y=self.note(self.a),self.note(self.b)

    def enable(self,root,folder):
        cfg=config(root)[1]
        update(root,dict(route="obsidian",exchange=str(folder),device=root.name,
                         revision=revision(cfg),action="preferences"))

    def note(self,root):
        return root/"Obsidian"/"归档笔记"/"AI 对话"/"电力笔记.md"

    def sync(self,root):
        db=connect(root)
        try:
            cfg=config(root)[1]
            peers.run(root,cfg,db)
            return peers.status(root,cfg,db)
        finally:
            db.close()

    def conflict(self,root):
        db=connect(root)
        try:
            row=db.execute("SELECT conflict FROM peer_state WHERE conflict IS NOT NULL").fetchone()
            return json.loads(row[0])
        finally:
            db.close()

    def decide(self,root,choice,merged="",token=None,action="resolve"):
        return action_result(root,dict(action=action,name=self.x.name,choice=choice,
            revision=revision(config(root)[1]),token=token or self.conflict(root)["token"],
            merged=merged,confirmed="on"))

    def pair(self):
        atomic(self.x,"原文")
        self.sync(self.a)
        self.sync(self.b)
        self.assertEqual(self.y.read_bytes(),self.x.read_bytes())

    def diverge(self):
        self.pair()
        atomic(self.x,"Mac 修订")
        atomic(self.y,"Windows 修订")
        self.sync(self.a)
        self.assertEqual(self.sync(self.b)["conflicts"],1)
        self.assertEqual(self.y.read_bytes(),"Windows 修订".encode())
        self.assertEqual(len(list(self.store.glob("*.json"))),2)

    def test_archive_pipeline_and_outage(self):
        self.pair()
        self.share.rename(self.tmp/"offline")
        atomic(self.x,"在飞机上")
        db=connect(self.a)
        try:
            with patch("kbsync.scan"):
                status=run(self.a,config(self.a)[1],db,manual=True)
            self.assertIn("离线",status["devices"]["error"])
            self.assertEqual(db.execute("SELECT outcome FROM sync_runs").fetchone()[0],"需检查")
        finally:
            db.close()
        self.assertFalse(self.share.exists())
        (self.tmp/"offline").rename(self.share)
        self.assertFalse(self.sync(self.a)["error"])
        self.sync(self.b)
        self.assertEqual(self.y.read_bytes(),"在飞机上".encode())

    def test_edit_draft_and_merge(self):
        self.diverge()
        atomic(self.y.with_name("无冲突.txt"),"继续")
        self.sync(self.b)
        self.sync(self.a)
        self.assertTrue(self.x.with_name("无冲突.txt").exists())
        text='两份修改\n</textarea><script>alert(1)</script>\n'+"中"*24000
        self.assertFalse(self.decide(self.b,"edited",text,action="draft")[1])
        page=render(self.b,config(self.b)[1],"token",view="devices")
        self.assertIn("&lt;/textarea&gt;",page)
        self.assertNotIn("<script>alert",page)
        self.assertEqual(len(list(self.store.glob("*.json"))),3)
        self.assertFalse(self.decide(self.b,"edited",text)[1])
        self.sync(self.a)
        self.assertEqual(self.x.read_bytes(),text.encode())
        self.assertEqual(self.y.read_bytes(),text.encode())
        self.assertEqual(self.sync(self.b)["conflicts"],0)
        self.assertEqual(len(list(self.store.glob("*.json"))),4)
        self.assertTrue(list((self.b/"backups/devices").rglob("*.txt")))

    def test_review_before_publish_and_escape_diff(self):
        self.diverge()
        page=render(self.b,config(self.b)[1],"token",view="devices")
        self.assertIn("查看行差异",page)
        self.assertIn("+Mac 修订",page)
        self.assertIn("-Windows 修订",page)
        _,err=action_result(self.b,dict(action="resolve",revision=revision(config(self.b)[1]),
                            name=self.x.name,choice="local",merged="",token=self.conflict(self.b)["token"]))
        self.assertTrue(err)
        self.assertEqual(len(list(self.store.glob("*.json"))),2)
        self.assertEqual(self.sync(self.b)["conflicts"],1)

    def test_choose_remote(self):
        self.diverge()
        remote=next(iter(self.conflict(self.b)["remote"]))
        self.assertFalse(self.decide(self.b,remote)[1])
        self.assertEqual(self.y.read_bytes(),self.x.read_bytes())

    def test_choose_local_reject_stale(self):
        self.diverge()
        old=self.conflict(self.b)["token"]
        atomic(self.x,"新稿")
        self.sync(self.a)
        self.assertTrue(self.decide(self.b,"local",token=old)[1])
        self.sync(self.b)
        self.assertTrue(self.decide(self.b,"local",token=old)[1])
        self.assertFalse(self.decide(self.b,"local")[1])
        self.sync(self.a)
        self.assertEqual(self.x.read_bytes(),"Windows 修订".encode())

    def test_concurrent_offline_publication_and_resolution(self):
        self.pair()
        other=self.tmp/"网盘 B"
        # Two independent cloud replicas previously in agreement.
        shutil.copytree(self.share,other)
        self.enable(self.b,other)
        self.sync(self.b)
        atomic(self.x,"分支 A")
        atomic(self.y,"分支 B")
        self.sync(self.a)
        self.sync(self.b)
        shutil.copytree(other,self.share,dirs_exist_ok=True)
        shutil.copytree(self.share,other,dirs_exist_ok=True)
        self.assertEqual(self.sync(self.a)["conflicts"],1)
        self.assertEqual(self.sync(self.b)["conflicts"],1)
        self.assertEqual(len(self.conflict(self.a)["remote"]),2)
        self.assertFalse(self.decide(self.a,"edited","AB")[1])
        shutil.copytree(self.share,other,dirs_exist_ok=True)
        self.assertEqual(self.sync(self.b)["conflicts"],0)
        self.assertEqual(self.y.read_bytes(),b"AB")

    def test_out_of_order_and_corrupt_versions(self):
        atomic(self.x,"v1")
        self.sync(self.a)
        parent=next(self.store.iterdir())
        atomic(self.x,"v2")
        self.sync(self.a)
        data=parent.read_bytes()
        parent.unlink()
        self.assertIn("补齐",self.sync(self.b)["error"])
        self.assertFalse(self.y.exists())
        atomic(parent,"truncated")
        self.assertIn("不完整",self.sync(self.b)["error"])
        atomic(parent,data)
        self.sync(self.b)
        self.assertEqual(self.y.read_bytes(),b"v2")

    def test_kill_process_after_publish_before_receipt(self):
        atomic(self.x,"first")
        code="""
import os,sys,peers
from core import config,connect,atomic
root,cfg=config(sys.argv[1])
def crash(path,raw):
    atomic(path,raw)
    os._exit(43)
peers.atomic=crash
peers.synchronize(root,cfg,connect(root))
"""
        result=subprocess.run([sys.executable,"-c",code,str(self.a)],cwd=APP,timeout=30)
        self.assertEqual(result.returncode,43)
        self.assertEqual(self.sync(self.a)["pending"],0)
        self.sync(self.b)
        self.assertEqual(self.y.read_bytes(),b"first")
        self.assertEqual(len(list(self.store.glob("*.json"))),1)

    def test_interrupted_merge_then_external_edit(self):
        self.diverge()
        original=peers.atomic
        def busy(path,data):
            if path==self.y:
                raise PermissionError("locked")
            original(path,data)
        with patch.object(peers,"atomic",busy):
            self.assertTrue(self.decide(self.b,"edited","AB")[1])
        self.assertEqual(self.y.read_bytes(),"Windows 修订".encode())
        atomic(self.y,"编辑器又写了")
        self.assertIn("变化",self.sync(self.b)["error"])
        self.assertEqual(self.sync(self.b)["conflicts"],1)
        self.assertEqual(self.y.read_bytes(),"编辑器又写了".encode())

    def test_untrusted_paths_and_disabled_mode(self):
        for name in ["../outside.md","/tmp/other.md","bad\\note.txt","CON.md","foo:bar.md",".private/a.md"]:
            with self.assertRaises(ValueError):
                peers.check_name(name)
        with self.assertRaises(ValueError):
            self.enable(self.a,self.a/"Obsidian")
        self.enable(self.a,"")
        atomic(self.x,"private")
        self.assertIsNone(self.sync(self.a))
        self.assertFalse(self.store.exists())
        self.store.mkdir()
        raw=peers.encode(dict(schema=1,name="../escape.md",parents=[],text="x",time="",device=""))
        atomic(self.store/(digest(raw)+".json"),raw)
        self.assertTrue(self.sync(self.b)["error"])
        self.assertFalse((self.y.parent.parent/"escape.md").exists())

    def test_no_hidden_or_binary_files_and_no_delete_propagation(self):
        atomic(self.x.with_name("x.pdf"),b"private")
        atomic(self.x.with_name(".private.md"),"private")
        self.pair()
        self.x.unlink()
        self.sync(self.a)
        self.assertEqual(self.x.read_bytes(),self.y.read_bytes())
        self.assertEqual(len(list(self.store.glob("*.json"))),1)
