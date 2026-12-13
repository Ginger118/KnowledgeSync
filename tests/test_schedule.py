import json
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from core import atomic, config, connect, now, store
from filelock import file_lock
import install
from kbsync import run
from schedule import describe, mac_trigger, next_run, parse_schedule
from settings_ui import action_result, perform, render, revision
from windows_worker import task_xml


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root/"Obsidian").mkdir()
        self.cfg = {"start_day":"2000-01-01","route":"obsidian","paused":True,
                    "product":"personal-knowledge-sync","custom":1}
        atomic(self.root/"config.json",json.dumps(self.cfg))
        self.db=connect(self.root)
        self.addCleanup(self.db.close)
        with self.db:
            store(self.db,"Codex","test","1",now(),"user","样本","不写入日志","")

    def action(self, action, **fields):
        return perform(self.root,{"action":action,"revision":revision(config(self.root)[1]),**fields})

    def test_intervals(self):
        for n in (1,5,15,480,1440):
            plan=parse_schedule({"kind":"interval","minutes":str(n)})
            self.assertEqual(mac_trigger(plan)["StartInterval"],n*60)
            self.assertTrue(mac_trigger(plan)["RunAtLoad"])
            task=ET.fromstring(task_xml("user","py",APP,self.root,plan))
            self.assertEqual(task.find(".//{*}Interval").text, f"PT{n}M")
        anchor=datetime(2026,12,13,8,1)
        self.assertEqual(next_run({"kind":"interval","minutes":30},anchor.timestamp(),
                                  anchor.replace(hour=10)),anchor.replace(hour=10,minute=31))

    def test_bad_form_never_changes_system(self):
        bad=[dict(kind="interval",minutes=i) for i in ("0","-2","1441","3.14","1e2","")]
        bad.extend([dict(kind="calendar",at="13:00"),dict(kind="calendar",at="25:10",day1="on"),
                    dict(kind="calendar",at="09:59",day9="on"),dict(kind="other")])
        with patch("install.register") as reg:
            for form in bad:
                with self.assertRaises(ValueError):
                    self.action("plan",**form)
            reg.assert_not_called()
        self.assertEqual(config(self.root)[1],self.cfg)

    def test_weekly_both_platforms_and_rollover(self):
        plan=parse_schedule(dict(kind="calendar",at="08:07",day1="on",day7="on"))
        trigger=mac_trigger(plan)
        self.assertNotIn("RunAtLoad",trigger)
        self.assertEqual(trigger["StartCalendarInterval"],[{"Hour":8,"Minute":7,"Weekday":d} for d in (1,0)])
        task=ET.fromstring(task_xml("user","py",APP,self.root,plan))
        self.assertIsNone(task.find(".//{*}Repetition"))
        self.assertIsNotNone(task.find(".//{*}Sunday"))
        self.assertIsNotNone(task.find(".//{*}Monday"))
        self.assertEqual(next_run(plan,clock=datetime(2026,12,13,8,7)),datetime(2026,12,14,8,7))
        self.assertEqual(next_run(plan,clock=datetime(2026,12,14,9)),datetime(2026,12,20,8,7))
        self.assertEqual(describe(dict(plan,days=list(range(1,6)))),"周一至周五 08:07")

    def test_edit_start_change_stop_and_stale_form(self):
        with patch("install.registered",return_value=False) as active,patch("install.deploy"), \
             patch("install.state_location",return_value=self.root),patch("install.register") as register, \
             patch("install.disable") as disable:
            self.action("plan",kind="interval",minutes="60")
            register.assert_not_called()
            self.assertTrue(config(self.root)[1]["paused"])
            with self.assertRaisesRegex(ValueError,"刷新"):
                perform(self.root,{"action":"start","revision":revision(self.cfg)})
            self.action("start")
            self.assertEqual(register.call_args.args[2]["minutes"],60)
            active.return_value=True
            self.assertFalse(config(self.root)[1]["paused"])
            self.action("plan",kind="calendar",at="10:15",day2="on")
            self.assertEqual(register.call_args.args[2]["days"],[2])
            page=render(self.root,config(self.root)[1],"nonce")
            self.assertIn("预计下次执行",page)
            self.assertIn("每周二 10:15",page)
            self.action("stop")
            disable.assert_called_once()
            self.action("preferences",route="obsidian")
            self.assertTrue(config(self.root)[1]["paused"])
            self.assertEqual(config(self.root)[1]["custom"],1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM entries").fetchone()[0],1)

    def test_registration_rollback(self):
        original=dict(self.cfg,paused=False)
        atomic(self.root/"config.json",json.dumps(original))
        with patch("install.registered",return_value=True),patch("install.deploy"), \
             patch("install.state_location",return_value=self.root),patch("install.register",side_effect=[OSError(),None]) as reg:
            with self.assertRaisesRegex(RuntimeError,"原设置"):
                self.action("plan",kind="interval",minutes="30")
            self.assertEqual(reg.call_args.args[2]["minutes"],5)
        self.assertEqual(config(self.root)[1],original)

    def test_manual_while_paused_and_worker_lock(self):
        with file_lock(self.root/"sync.lock"):
            msg,error=action_result(self.root,{"action":"once","revision":revision(self.cfg)})
            self.assertIn("正在执行",error)
        with patch("kbsync.scan") as scan:
            run(self.root,self.cfg,self.db,native=True)
            scan.assert_not_called()
            self.assertIn("已完成",self.action("once"))
            scan.assert_called_once()
        self.assertTrue(config(self.root)[1]["paused"])
        self.assertEqual(len(list((self.root/"Obsidian").rglob("*.md"))),1)
        row=self.db.execute("SELECT * FROM sync_runs").fetchone()
        self.assertEqual(row["origin"],"手动")
        self.assertNotIn("不写入日志",str(dict(row)))
        self.assertEqual(row["pending"],0)

    def test_failed_and_incomplete_runs(self):
        atomic(self.root/"config.json",json.dumps(dict(self.cfg,paused=False,route="feishu")))
        with patch("kbsync.scan",side_effect=OSError("not logged")):
            with self.assertRaises(OSError):
                run(self.root,self.cfg,self.db,native=True)
        with patch("kbsync.scan"):
            run(self.root,self.cfg,self.db,native=True)
        rows=self.db.execute("SELECT * FROM sync_runs ORDER BY id").fetchall()
        self.assertEqual((rows[0]["detail"],rows[0]["outcome"]),("OSError","失败"))
        self.assertEqual((rows[1]["origin"],rows[1]["outcome"],rows[1]["pending"]),("定时","需检查",1))

    def test_deploy_includes_all_manager_assets(self):
        with patch.object(install,"SUPPORT",self.root/"support"),patch("install.write_native"):
            app=install.deploy(self.root)
            for name in ("VERSION","schedule.py","settings_ui.py","settings.html","kbsync.py"):
                self.assertEqual((app/name).read_bytes(),(APP/name).read_bytes())
