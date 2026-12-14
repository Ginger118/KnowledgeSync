"""Entry point for the Windows shortcuts and per-user installer."""
import ctypes
from pathlib import Path
import subprocess
import sys

import install
from core import HERE
from settings_ui import serve


def remove_worker():
    """Leave a separately deployed portable installation and all notes alone."""
    owner = install.SUPPORT / "setup-owner.txt"
    if not owner.is_file() or Path(owner.read_text(encoding="utf-8")) != HERE:
        return
    import winreg
    import windows_worker as worker
    _, task = worker.identity()
    query = subprocess.run(["schtasks.exe", "/query", "/tn", task], capture_output=True)
    if query.returncode == 0:
        worker.stop_task()
        subprocess.run(["schtasks.exe", "/delete", "/tn", task, "/f"], check=True)
    expected = install.SUPPORT / (worker.HOST + ".json")
    for browser in (r"Google\Chrome", r"Microsoft\Edge"):
        key = rf"Software\{browser}\NativeMessagingHosts\{worker.HOST}"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0,
                                winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as h:
                if Path(winreg.QueryValueEx(h, "")[0]) == expected:
                    winreg.DeleteValue(h, "")
        except FileNotFoundError:
            pass
    owner.unlink(missing_ok=True)


def main():
    if sys.argv[1:] == ["--uninstall"]:
        remove_worker()
        return
    # pythonw has no standard handles. Keep the manager in this process.
    root = install.prepare()
    serve(root)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.argv[1:] != ["--uninstall"]:
            ctypes.windll.user32.MessageBoxW(None, f"管理器启动失败。\n{exc}", "KnowledgeSync", 16)
        else:
            print(exc, file=sys.stderr)
        sys.exit(1)
