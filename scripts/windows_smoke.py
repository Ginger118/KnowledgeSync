"""Native registration test exclusively for the disposable Windows CI account."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from unittest.mock import patch

APP=Path(sys.argv[1]) if len(sys.argv)==2 else Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))


def main():
    if os.name!="nt" or os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        sys.exit("Run the native registration smoke test on a GitHub-hosted Windows runner.")
    import winreg
    import install
    import windows_worker as worker
    from core import atomic, now
    from kbsync import initialize
    sid,_=worker.identity()
    task="KnowledgeSync-CI-"+uuid.uuid4().hex
    keys=[rf"Software\{b}\NativeMessagingHosts\{worker.HOST}" for b in (r"Google\Chrome",r"Microsoft\Edge")]
    for key in keys:
        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER,key).Close()
        except FileNotFoundError:
            continue
        raise RuntimeError("Existing native host on CI machine")
    with tempfile.TemporaryDirectory() as tmp:
        support=Path(tmp)/"测试 space"
        runtime=support/"app"
        root=support/"Data"
        shutil.copytree(APP,runtime,ignore=shutil.ignore_patterns(".git","__pycache__","dist"))
        initialize(root)
        atomic(support/"data-path.txt",str(root))
        try:
            with patch.object(install,"SUPPORT",support):
                install.write_native(runtime,root)
            for key in keys:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key) as entry:
                    manifest=Path(winreg.QueryValueEx(entry,"")[0])
                    assert Path(json.loads(manifest.read_bytes())["path"]).is_file()
            data=json.dumps({"schema":1,"source":"Gemini","conversation_id":"smoke",
                             "messages":[{"id":"1","role":"user","text":"测试","at":now()}]}).encode()
            frame=struct.pack("=I",len(data))+data
            reply=subprocess.check_output(["cmd.exe","/d","/c","receive.cmd"],cwd=support,input=frame,timeout=30)
            assert len(reply)==4+struct.unpack("=I",reply[:4])[0] and json.loads(reply[4:])["ok"]
            with patch.object(worker,"identity",return_value=(sid,task)):
                worker.register_task(runtime,root)
                subprocess.run(["schtasks.exe","/run","/tn",task],check=True)
                for _ in range(60):
                    if (root/"status.json").exists() and json.loads((root/"status.json").read_bytes()).get("native_last_run"):
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError("Scheduled task did not report a completed sync")
                assert worker.task_enabled()
                worker.stop_task()
                assert not worker.task_enabled()
                worker.register_task(runtime,root,{"kind":"calendar","days":[1,5,7],"at":"09:10"})
                assert worker.task_enabled()
                worker.stop_task()
                assert not worker.task_enabled()
            print("Windows native messaging and schedule run/stop passed")
        finally:
            subprocess.run(["schtasks.exe","/delete","/tn",task,"/f"],capture_output=True)
            for key in keys:
                try:winreg.DeleteKey(winreg.HKEY_CURRENT_USER,key)
                except FileNotFoundError:pass


if __name__=="__main__":
    main()
