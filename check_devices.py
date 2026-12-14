"""Offline self-check of the shipped application. Uses only disposable data."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from core import atomic, config, connect
from kbsync import initialize
from settings_ui import perform, render, revision, update
import peers


def check():
    with TemporaryDirectory() as temp:
        base=Path(temp).resolve()
        share=base/"交换"
        share.mkdir()
        first,second=base/"Mac",base/"Windows"
        for root in (first,second):
            with patch("kbsync.discover_drive",return_value=[]), patch("kbsync.discover_feishu",return_value=None):
                initialize(root)
            update(root,dict(route="obsidian",action="preferences",exchange=str(share),
                             device=root.name,revision=revision(config(root)[1])))
        def sync(root):
            with closing(connect(root)) as db:
                peers.synchronize(root,config(root)[1],db)
        name="检查.md"
        path=Path("Obsidian","归档笔记","AI 对话",name)
        atomic(first/path,"原稿")
        sync(first)
        sync(second)
        assert (second/path).read_bytes()==(first/path).read_bytes()
        atomic(first/path,"A")
        atomic(second/path,"B")
        sync(first)
        sync(second)
        cfg=config(second)[1]
        with patch("install.registered",return_value=False):
            assert 'id="merge"' in render(second,cfg,"check",view="devices")
        with closing(connect(second)) as db:
            token=json.loads(db.execute("SELECT conflict FROM peer_state").fetchone()[0])["token"]
        form=dict(action="resolve",revision=revision(cfg),token=token,name=name,
                  choice="edited",merged="A+B",confirmed="on")
        with patch("peers.finish",side_effect=InterruptedError):
            try:
                perform(second,form)
            except InterruptedError:
                pass
            else:
                raise AssertionError("No journal entry")
        sync(second)
        sync(first)
        assert (first/path).read_bytes()==(second/path).read_bytes()==b"A+B"
        assert len(list(share.rglob("*.json")))==3
        print("PASS | 双端传送、冲突检测、合并发布和中断恢复均通过。")
        print("本次检查仅使用临时目录，未修改个人笔记或系统计划。")


if __name__=="__main__":
    check()
