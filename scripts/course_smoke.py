"""Run the interactive lesson flow in an isolated headless Chrome profile."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

APP = Path(__file__).resolve().parents[1]


def browser_binary():
    for candidate in [os.environ.get("CHROME_BIN"), shutil.which("google-chrome"),
                      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      Path(os.environ.get("PROGRAMFILES", ".")) / "Google/Chrome/Application/chrome.exe"]:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("Chrome is required for the course UI smoke test")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        original = (APP / "Agent-Lab.html").read_text(encoding="utf-8")
        flow = (APP / "tests/course-flow.js").read_text(encoding="utf-8")
        page = base / "course.html"
        page.write_text(original.replace("</body>", "<script>" + flow + "</script></body>"), encoding="utf-8")
        run = subprocess.run([browser_binary(), "--headless", "--disable-gpu", "--no-first-run",
                              "--disable-background-networking", "--user-data-dir=" + str(base / "profile"),
                              "--dump-dom", page.as_uri()], capture_output=True, timeout=45)
        if run.returncode or b'data-course-test="passed"' not in run.stdout:
            raise RuntimeError("Course interaction checks failed, Chrome exit " + str(run.returncode))
        print("Course interaction checks passed")
