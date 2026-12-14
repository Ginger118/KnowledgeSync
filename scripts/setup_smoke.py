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


def manager(app, base, shortcut):
    # Start the actual shell link. Isolate browser capture in a test-only module
    # ahead of the standard library, leaving all application scripts intact.
    capture = base / "browser.txt"
    stub = base / "browser-stub"
    stub.mkdir()
    (stub / "webbrowser.py").write_text(
        "import pathlib,sys,os\n"
        "def open(url):\n"
        "    assert pathlib.Path(sys.executable).name.lower()=='pythonw.exe'\n"
        "    assert pathlib.Path(sys.argv[0]).name=='windows_manager.py'\n"
        "    return (pathlib.Path(__file__).parent.parent/'browser.txt').write_text("
        "str(os.getpid())+' '+url)\n",encoding="utf-8")
    pth = app/"runtime/python312._pth"
    original = pth.read_bytes()
    assert (app/"windows_manager.py").read_bytes()==(ROOT/"windows_manager.py").read_bytes()
    try:
        pth.write_bytes(b"../../../browser-stub\n"+original)
        os.startfile(str(shortcut))
        for _ in range(200):
            if capture.exists() and capture.stat().st_size:
                break
            time.sleep(0.1)
        pid, url = capture.read_text().split()
        assert pid.isdigit() and url.startswith("http://127.0.0.1:")
        client = build_opener(ProxyHandler({}))
        with client.open(url,timeout=15) as response:
            page = response.read().decode()
        assert "多设备同步" in page
        token = re.search('name="csrf" value="([^"]+)"',page)[1]
        # Open the process handle before requesting shutdown so even a
        # fast exit can be observed without a later process-name lookup.
        import _winapi
        handle = _winapi.OpenProcess(0x00100000 | 0x1000, False, int(pid))
        try:
            with client.open(url,urlencode(dict(csrf=token,action="close")).encode(),timeout=15) as response:
                assert "已关闭" in response.read().decode()
            assert _winapi.WaitForSingleObject(handle, 10000)==0, "Manager still running"
            assert _winapi.GetExitCodeProcess(handle)==0, "Manager exited with an error"
        finally:
            _winapi.CloseHandle(handle)
    finally:
        pth.write_bytes(original)


def smoke():
    if os.name!="nt" or os.environ.get("RUNNER_ENVIRONMENT")!="github-hosted":
        raise SystemExit("Requires a disposable GitHub Windows runner")
    setup = ROOT / "dist/KnowledgeSync-Setup.exe"
    assert setup.read_bytes()[:2] == b"MZ"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        app = base / "安装 测试" / "KnowledgeSync"
        data = Path(os.environ["LOCALAPPDATA"])/"KnowledgeSync/Data"
        assert not data.exists(), "Expected a fresh Windows account"
        desktop = Path(subprocess.check_output(["powershell.exe","-NoProfile","-Command",
                       "[Environment]::GetFolderPath('Desktop')"],text=True).strip())
        shortcut = desktop/"KnowledgeSync.lnk"
        assert not shortcut.exists()
        run(setup, *SILENT, "/DIR="+str(app), "/TASKS=desktopicon")
        assert shortcut.is_file()
        assert (app/"VERSION").read_text().strip()==(ROOT/"VERSION").read_text().strip()
        manager(app,base,shortcut)
        cfg = (data/"config.json").read_bytes()
        note = data/"保留.md"
        note.write_bytes(b"keep")
        run(setup,*SILENT)
        assert (app/"runtime/python.exe").is_file()
        run(app/"runtime/python.exe","-B","-X","utf8",app/"check_devices.py",cwd=app)
        assert note.read_bytes()==b"keep" and (data/"config.json").read_bytes()==cfg
        run(app/"unins000.exe",*SILENT)
        assert not shortcut.exists() and not (app/"runtime/python.exe").exists()
        assert note.read_bytes()==b"keep" and (data/"config.json").read_bytes()==cfg
        print("Setup, Unicode path, shortcut, pythonw UI, reinstall, uninstall and retained data passed")


if __name__ == "__main__":
    smoke()
