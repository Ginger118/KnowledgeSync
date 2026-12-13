"""Check the manager's desktop and narrow layouts in an isolated Chrome profile."""
import html
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from course_smoke import APP, browser_binary
sys.path.insert(0, str(APP))
from core import connect
from settings_ui import render


def check():
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        connect(base).close()
        with patch("install.registered",return_value=False):
            page=render(base,{"route":"obsidian","start_day":"2026-01-01"},"browsercheck")
        # Use real CSS viewport widths, unaffected by a host window's minimum size.
        frames="".join(f'<iframe width="{n}" height="780" srcdoc="{html.escape(page,quote=True)}"></iframe>'
                       for n in [375,1080])
        test=base/"manager.html"
        test.write_text('<!doctype html><meta charset="utf-8">'+frames+"""
<script>
window.onload=()=>{
  for (const frame of document.querySelectorAll('iframe')){
    const doc=frame.contentDocument, find=s=>doc.querySelector(s)
    const fits=()=>doc.documentElement.scrollWidth<=frame.contentWindow.innerWidth
    if(!fits() || !find('.hero').offsetWidth)throw Error('layout')
    find('#edit-plan').click()
    find('[data-min="480"]').click()
    if(!find('dialog').open || find('[name="minutes"]').value!=='480')throw Error('minutes')
    find('[data-kind="calendar"]').click()
    find('[data-days="5"]').click()
    if(!fits() || doc.querySelectorAll('.days input:checked').length!==5)throw Error('calendar')
    find('[data-cancel]').click()
    find('nav [data-view="settings"]').click()
    if(!fits() || !find('#preferences').offsetWidth)throw Error('settings')
    find('[value="feishu"]').click()
    if(!find('#cloud').open)throw Error('route')
    find('nav [data-view="logs"]').click()
    if(!fits() || !find('.history').offsetWidth)throw Error('history')
  }
  document.body.setAttribute('data-checked','ok')
}
</script>""",encoding="utf-8")
        out=subprocess.check_output([browser_binary(),"--headless","--disable-gpu","--no-first-run",
                                     "--disable-background-networking","--user-data-dir="+str(base/"profile"),
                                     "--dump-dom",test.as_uri()],timeout=45)
        if b'<body data-checked="ok">' not in out:
            raise RuntimeError("Manager layout check failed")
        print("Manager controls and layouts passed")


if __name__=="__main__":
    check()
