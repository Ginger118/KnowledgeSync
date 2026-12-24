"""Exercise a released zip via its shipped CLI, outside the source checkout."""
import json
import os
from pathlib import Path
import subprocess
import re
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler
import sys
import tempfile
import zipfile


def check_launcher(app,env):
    # Exercise the same CMD launcher, with just automatic browser opening off.
    with subprocess.Popen(["cmd.exe","/d","/c","Start-Windows.cmd","--no-browser"],
                          cwd=app,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          encoding="utf-8") as proc:
        try:
            url=proc.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:"),url
            opener=build_opener(ProxyHandler({}))
            with opener.open(url,timeout=10) as response:
                page=response.read().decode()
            assert "多设备同步" in page
            csrf=re.search('name="csrf" value="([^"]+)"',page)[1]
            for action in ("refresh","close"):
                data=urlencode(dict(csrf=csrf,action=action,view="devices")).encode()
                with opener.open(url,data,timeout=15) as response:
                    text=response.read().decode()
                assert ("两台电脑" if action=="refresh" else "已关闭") in text
            assert proc.wait(timeout=20)==0
            print("Windows CMD, loopback manager and clean shutdown passed")
        finally:
            if proc.poll() is None:
                subprocess.run(["taskkill.exe","/t","/f","/pid",str(proc.pid)],capture_output=True)


def smoke(package):
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        with zipfile.ZipFile(package) as z:
            z.extractall(base/"package")
        app=base/"package/KnowledgeSync"
        data=base/"归档 data"
        home=base/"user"
        home.mkdir()
        env=dict(os.environ,HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/"Roaming"),
                 LOCALAPPDATA=str(home/"Local"),PYTHONUTF8="1")
        python = sys.executable
        if os.name=="nt" and "Windows" in Path(package).name:
            python = str(app/"runtime/python.exe")
            assert (app/"Start-Windows.cmd").is_file()
            # Run the shipped interpreter with no system Python available.
            env["PATH"] = str(Path(os.environ["SystemRoot"])/"System32")
            check_launcher(app,env)
            subprocess.run(["cmd.exe","/d","/c","Check-Windows.cmd","--ci"],
                           cwd=app,env=env,timeout=30,check=True)
            subprocess.run([python,"-X","utf8",str(app/"install.py"),"status"],
                           cwd=app,env=env,timeout=30,check=True,stdout=subprocess.PIPE)
            if os.environ.get("GITHUB_ACTIONS")=="true":
                subprocess.run([python,"-X","utf8",str(Path(__file__).with_name("windows_smoke.py").resolve()),
                                str(app)],cwd=app,env=env,timeout=150,check=True)
        else:
            subprocess.run([python,"-X","utf8",str(app/"check_devices.py")],cwd=app,env=env,timeout=30,check=True)
        def cli(*args):
            return subprocess.check_output([python,"-X","utf8",str(app/"kbsync.py"),
                                            "--root",str(data),*args],cwd=app,env=env,encoding="utf-8")
        for name in ("README.md", "TECHNICAL.md"):
            assert (app/name).is_file()
        illustration=Path("docs/images/chat-to-notebook.webp")
        assert (app/illustration).read_bytes()==(Path(__file__).resolve().parents[1]/illustration).read_bytes()
        course=app/"Agent-Lab.html"
        assert course.is_file() and "我的任务交接单" in course.read_text(encoding="utf-8")
        cli("init")
        packet={"schema":1,"source":"ChatGPT","conversation_id":"smoke","title":"双平台验收",
                "messages":[{"id":"m1","at":"2026-01-01T12:00:00+08:00","role":"user","text":"中文 🌲"}]}
        cfg=json.loads((data/"config.json").read_bytes())
        cfg["start_day"]="2026-01-01"
        (data/"config.json").write_text(json.dumps(cfg),encoding="utf-8")
        (data/"inbox/sample.kbsync.json").write_text(json.dumps(packet),encoding="utf-8")
        preview = json.loads(cli("publish", "--packet", str(data/"inbox/sample.kbsync.json"),
                                 "--doc", "https://example.feishu.cn/wiki/Example"))
        assert preview["status"] == "preview" and "中文 🌲" in preview["xml"]
        assert not cli("export")
        cli("route","relay")
        result=json.loads(cli("sync"))
        assert result["sinks"]["local"]["waiting_for_feishu"]==1
        cli("route","obsidian")
        for _ in range(2):
            result=json.loads(cli("sync"))
            assert result["sinks"]["local"]["delivered"]==1
        notes=list((data/"Obsidian").rglob("*.md"))
        assert len(notes)==1 and notes[0].read_text(encoding="utf-8").count("中文 🌲")==1
        assert "同步设置" in (app/"settings.html").read_text(encoding="utf-8")
        assert "直连 Obsidian" in (data/"归档面板.html").read_text(encoding="utf-8")
        assert course.resolve().as_uri() in (data/"归档面板.html").read_text(encoding="utf-8")
        assert json.loads(cli("export","--after","0"))["text"]=="中文 🌲"
        visual,=json.loads(cli("cast","run","image","test prompt"))
        assert visual["status"]=="handoff" and "Nano Banana" in Path(visual["brief"]).read_text(encoding="utf-8")
        assert (app/".agents/skills/gemini-design/SKILL.md").is_file()
        if "macOS" in Path(package).name:
            assert (app/"Creative.command").is_file()
        else:
            assert "action=creative" in (app/"KnowledgeSync.cmd").read_text(encoding="utf-8")
        print("Package CLI smoke passed:",Path(package).name)


if __name__=="__main__":
    for path in sys.argv[1:]:
        smoke(path)
