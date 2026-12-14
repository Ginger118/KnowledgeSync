"""Exercise the real Inno Setup binary only on a disposable Windows runner."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]


def run(*args, **opts):
    subprocess.run(list(args), check=True, timeout=90, **opts)


def manager(app, base, env):
    # Exercise pythonw with no console. Replace just the browser, inside this test process.
    capture = base / "browser.txt"
    source = ("import sys,webbrowser,runpy,pathlib;"
              "webbrowser.open=lambda url:pathlib.Path(sys.argv[1]).write_text(url);"
              "runpy.run_path('windows_manager.py',run_name='__main__')")
    with subprocess.Popen([app/"runtime/pythonw.exe","-B","-X","utf8","-c",source,capture],
                          cwd=app,env=env) as proc:
        try:
            for _ in range(150):
                if capture.exists() and capture.stat().st_size:
                    break
                assert proc.poll() is None, "pythonw exited early"
                time.sleep(0.1)
            url = capture.read_text()
            assert url.startswith("http://127.0.0.1:")
            client = build_opener(ProxyHandler({}))
            with client.open(url,timeout=15) as response:
                page = response.read().decode()
            assert "多设备同步" in page
            token = re.search('name="csrf" value="([^"]+)"',page)[1]
            with client.open(url,urlencode(dict(csrf=token,action="close")).encode(),timeout=15) as response:
                assert "已关闭" in response.read().decode()
            assert proc.wait(timeout=10)==0
        finally:
            if proc.poll() is None:
                proc.kill()


def smoke():
    if os.name!="nt" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        raise SystemExit("Requires a disposable GitHub Windows runner")
    setup = ROOT / "dist/KnowledgeSync-Setup.exe"
    assert setup.read_bytes()[:2] == b"MZ"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        app = base / "安装 测试" / "KnowledgeSync"
        home = base / "home"
        home.mkdir()
        env = dict(os.environ,USERPROFILE=str(home),APPDATA=str(home/"Roaming"),
                   LOCALAPPDATA=str(home/"Local"),PATH=str(Path(os.environ["SystemRoot"])/"System32"))
        desktop = Path(subprocess.check_output(["powershell.exe","-NoProfile","-Command",
                       "[Environment]::GetFolderPath('Desktop')"],text=True).strip())
        shortcut = desktop/"KnowledgeSync.lnk"
        assert not shortcut.exists()
        run(setup, *SILENT, "/DIR="+str(app), "/TASKS=desktopicon")
        assert shortcut.is_file()
        run("powershell.exe","-NoProfile","-Command",
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:KS_LINK);"
            "if ($s.TargetPath -ne ($env:KS_DIR+'\\runtime\\pythonw.exe') -or "
            "!$s.Arguments.Contains($env:KS_DIR+'\\windows_manager.py')) {exit 1}",
            env=dict(os.environ,KS_LINK=str(shortcut),KS_DIR=str(app)))
        assert (app/"VERSION").read_bytes()==(ROOT/"VERSION").read_bytes()
        manager(app,base,env)
        data = home/"Local/KnowledgeSync/Data"
        cfg = (data/"config.json").read_bytes()
        note = data/"保留.md"
        note.write_bytes(b"keep")
        run(setup,*SILENT)
        assert (app/"runtime/python.exe").is_file()
        run(app/"runtime/python.exe","-B","-X","utf8",app/"check_devices.py",cwd=app,env=env)
        assert note.read_bytes()==b"keep" and (data/"config.json").read_bytes()==cfg
        run(app/"unins000.exe",*SILENT)
        assert not shortcut.exists() and not (app/"runtime/python.exe").exists()
        assert note.read_bytes()==b"keep" and (data/"config.json").read_bytes()==cfg
        print("Setup, Unicode path, shortcut, pythonw UI, reinstall, uninstall and retained data passed")


if __name__ == "__main__":
    smoke()
