import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from core import atomic, config, connect, file_lock, now, store
from kbsync import dispatch, pending, run, status
from routes import sinks_for
from settings_ui import render, revision, update
from sources import export_conversations
from windows_worker import task_xml
from test_sync import Remote


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        (self.root/"Obsidian").mkdir()
        self.db=connect(self.root)
        self.cloud=Remote()
        self.cfg={"feishu":{"cli":"unused","space":"space","parent":"parent"},"vault":None,"start_day":"2026-01-01"}
        self.patch=patch("routes.Feishu",return_value=self.cloud)
        self.patch.start()
        with self.db:
            store(self.db,"Gemini","thread","m",now(),"user","样例","原文","")
    def tearDown(self):
        self.patch.stop()
        self.db.close()
        self.tmp.cleanup()
    def sync(self,mode):
        self.cfg['route']=mode
        dispatch(self.db,sinks_for(self.root,self.cfg),True)
    def notes(self):
        return list((self.root/"Obsidian").rglob("*.md"))
    def test_direct_even_when_feishu_offline(self):
        self.cloud.fault="offline"
        self.sync("obsidian")
        self.assertEqual(len(self.notes()),1)
        self.assertEqual(self.cloud.writes,0)
    def test_cloud_only_then_relay_reads_edited_cloud_text(self):
        self.sync("feishu")
        self.assertFalse(self.notes())
        run_text=self.cloud.blocks[0]['text']['elements'][0]['text_run']
        run_text['content']=run_text['content'].replace("原文","飞书内核实后的正文")
        self.sync("relay")
        self.assertIn("飞书内核实后的正文",self.notes()[0].read_text(encoding="utf-8"))
        self.assertEqual(self.cloud.writes,1)
        self.sync("parallel")
        self.assertEqual(self.notes()[0].read_text(encoding="utf-8").count("飞书内核实后的正文"),1)
    def test_relay_outage_and_lost_ack(self):
        for fault in ["offline","lost_ack"]:
            self.cloud.fault=fault
            self.sync("relay")
            self.assertFalse(self.notes())
            self.assertEqual(status(self.root,self.cfg,self.db)["sinks"]["local"]["waiting_for_feishu"],1)
        self.sync("relay")
        self.assertEqual(len(self.notes()),1)
        self.assertEqual(self.cloud.writes,1)
    def test_without_config(self):
        self.cfg["feishu"]=None
        self.sync("relay")
        self.assertFalse(self.notes())
        self.assertEqual(status(self.root,self.cfg,self.db)["sinks"]["feishu"]["pending"],1)
        self.sync("obsidian")
        self.assertEqual(len(self.notes()),1)
    def test_missing_cloud_block_can_recover(self):
        self.sync("feishu")
        block=self.cloud.blocks.pop()
        self.sync("relay")
        self.assertFalse(self.notes())
        self.cloud.blocks.append(block)
        self.sync("relay")
        self.assertEqual(len(self.notes()),1)
    def test_parallel_preserves_independent_receipts_after_restart(self):
        self.cloud.fault="offline"
        self.sync("parallel")
        self.assertEqual(len(self.notes()),1)
        self.db.close()
        self.db=connect(self.root)
        self.cloud.fault=None
        self.sync("parallel")
        self.assertEqual(len(self.cloud.blocks),1)
        self.assertEqual(len(self.notes()),1)
    def test_disconnected_vault_reconnects(self):
        vault=self.root/"外接盘"
        self.cfg["vault"]=str(vault)
        self.sync("relay")
        self.assertFalse(vault.exists())
        self.assertEqual(self.cloud.writes,1)
        vault.mkdir()
        self.sync("relay")
        self.assertEqual(len(list(vault.rglob("*.md"))),1)
        self.assertEqual(self.cloud.writes,1)
    def test_settings_and_stale_form(self):
        atomic(self.root/"config.json",json.dumps(self.cfg))
        page=render(self.root,self.cfg,"example")
        self.assertEqual(page.count('type="radio"'),4)
        form={"route":"feishu","revision":revision(self.cfg),"paused":"on","cli":str(self.root/"lark"),"parent":"node","space":"space"}
        update(self.root,form)
        self.assertTrue(config(self.root)[1]["paused"])
        with self.assertRaisesRegex(ValueError,"刷新"):
            update(self.root,form)
        with patch("kbsync.scan") as scan:
            out=run(self.root,self.cfg,self.db)
        self.assertTrue(out["paused"])
        scan.assert_not_called()
        self.assertFalse(self.notes())
    def test_multiple_batches(self):
        with self.db:
            for i in range(105):
                store(self.db,"Gemini","thread",str(i),now(),"user","样例",str(i),"")
        self.sync("obsidian")
        self.assertEqual(len(list(pending(self.db,"local"))),0)
        self.assertEqual(self.notes()[0].read_text(encoding="utf-8").count("<!-- ks:"),106)
    def test_lock_is_released_on_process_exit(self):
        path=self.root/"test.lock"
        code="from core import file_lock; from pathlib import Path; import sys;\nwith file_lock(Path(sys.argv[1]),wait=False): pass"
        with file_lock(path):
            run1=subprocess.run([sys.executable,"-c",code,str(path)],cwd=APP,capture_output=True)
            self.assertNotEqual(run1.returncode,0)
        subprocess.run([sys.executable,"-c",code,str(path)],cwd=APP,check=True)
    def test_streamed_export_and_corrupt_tail(self):
        rows=[{"t":"🌲"*70000},{"t":"结束"}]
        raw=json.dumps(rows,ensure_ascii=False).encode()
        self.assertEqual(list(export_conversations(io.BytesIO(raw))),rows)
        with self.assertRaises(ValueError):
            list(export_conversations(io.BytesIO(raw+b"garbage")))
    def test_scheduler_contract(self):
        xm=ET.fromstring(task_xml("S-1-5-21-42",Path("C:/Program Files/Python/pythonw.exe"),self.root/"知识 工具",self.root/"数据"))
        get=lambda tag:xm.find(".//{*}"+tag).text
        self.assertEqual(get("MultipleInstancesPolicy"),"IgnoreNew")
        self.assertEqual(get("Interval"),"PT5M")
        self.assertEqual(get("ExecutionTimeLimit"),"PT10M")
        self.assertEqual(get("LogonType"),"InteractiveToken")
        self.assertIn("--native",get("Arguments"))


if __name__=="__main__":
    unittest.main()
