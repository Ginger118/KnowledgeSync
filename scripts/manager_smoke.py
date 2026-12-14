"""Check the manager's desktop and narrow layouts in an isolated Chrome profile."""
import html
import json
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
        db=connect(base)
        from peers import paths
        cfg={"route":"obsidian","start_day":"2026-01-01","device":"Windows","exchange":str(base.parent/"Private exchange")}
        conflict={"token":"a"*64,"local":"本机文稿","remote":{"b"*64:{"device":"Mac","time":"2026-12-14T12:00","text":"另一份"}}}
        with db:
            db.execute("INSERT INTO peer_state(scope,name,conflict) VALUES(?,?,?)",
                       (paths(base,cfg)[2],"多设备测试.md",json.dumps(conflict)))
        db.close()
        with patch("install.registered",return_value=False):
            page=render(base,cfg,"browsercheck",view="devices")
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
    if(!fits() || !find('#merge').offsetWidth || !find('#publish').disabled)throw Error('conflict')
    doc.querySelectorAll('[data-copy]')[1].click()
    if(find('[name=merged]').value!=='另一份')throw Error('select draft')
    find('[name=confirmed]').click()
    if(find('#publish').disabled)throw Error('publish')
    find('[name=merged]').dispatchEvent(new frame.contentWindow.Event('input'))
    if(!find('#publish').disabled)throw Error('confirmation')
    find('nav [data-view="home"]').click()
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
