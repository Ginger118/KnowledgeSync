"""Per-user application installation and on-demand controls."""
import base64
import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import creative
from core import HERE, atomic, config_lock
from kbsync import initialize

HOME=Path.home()
WINDOWS = os.name == "nt"
SUPPORT=(Path(os.environ["LOCALAPPDATA"])/"KnowledgeSync" if WINDOWS else HOME/"Library/Application Support/KnowledgeSync")
LABEL="org.local.knowledge-sync"
HOST="org.local.knowledge_sync"


def state_location():
    def valid(p):
        try:
            return json.loads((p/"config.json").read_text(encoding="utf-8")).get("product")=="personal-knowledge-sync"
        except (OSError,ValueError):
            return False
    pointer=SUPPORT/"data-path.txt"
    if pointer.is_file() and valid(Path(pointer.read_text(encoding="utf-8").strip())):
        return Path(pointer.read_text(encoding="utf-8").strip())
    adjacent=HERE.parent/"KnowledgeData"
    if valid(adjacent):
        return adjacent
    candidates=[p for p in (HOME/"Documents/Codex").glob("*/*/KnowledgeData") if valid(p)]
    if len(candidates)==1:
        return candidates[0]
    return SUPPORT/"Data"


def main_vault():
    base=Path(os.environ["APPDATA"]) if WINDOWS else HOME/"Library/Application Support"
    registry=base/"obsidian/obsidian.json"
    if registry.is_file():
        items=list(json.loads(registry.read_text(encoding="utf-8")).get("vaults",{}).values())
        opened=[v for v in items if v.get("open")]
        chosen=opened if opened else items
        if len(chosen)==1 and (Path(chosen[0]["path"])/".obsidian").is_dir():
            return chosen[0]["path"]
    return None


def write_native(runtime,root):
    key=base64.b64decode(json.loads((runtime/"browser/manifest.json").read_text(encoding="utf-8"))["key"])
    hexid=hashlib.sha256(key).hexdigest()[:32]
    addon_id="".join(chr(97+int(c,16)) for c in hexid)
    manifest={"name":HOST,"description":"AI conversation local archive","type":"stdio",
              "allowed_origins":[f"chrome-extension://{addon_id}/"]}
    if WINDOWS:
        from windows_worker import register_browser
        register_browser(SUPPORT,manifest)
        return
    host=SUPPORT/"receive"
    command=shlex.join([sys.executable,str(runtime/"native.py"),str(root)])
    atomic(host,"#!/bin/sh\nexec "+command+"\n")
    host.chmod(0o700)
    manifest["path"]=str(host)
    for app in ["Google/Chrome","Microsoft Edge"]:
        location=HOME/"Library/Application Support"/app
        if location.is_dir():
            atomic(location/"NativeMessagingHosts"/(HOST+".json"),json.dumps(manifest))


def agent_plist(runtime,root,interpreter):
    return {"Label":LABEL,"ProgramArguments":[interpreter,str(runtime/"kbsync.py"),"--root",str(root),"sync","--native"],
            "StartInterval":300,"RunAtLoad":True,"ProcessType":"Background",
            "StandardOutPath":"/dev/null","StandardErrorPath":str(root/"worker-error.log")}


def install():
    os.umask(0o077)
    root=state_location()
    initialize(root)
    cfg_path=root/"config.json"
    with config_lock(root):
        cfg=json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["paused"]=False
        if not cfg.get("vault_explicit"):
            cfg["vault"]=cfg.get("vault") or main_vault()
        atomic(cfg_path,json.dumps(cfg,ensure_ascii=False,indent=2))
    runtime=SUPPORT/"app"
    runtime.mkdir(parents=True,exist_ok=True)
    vendor=HERE/"vendor/agent_cast"
    assets=[HERE/creative.SKILL,vendor/"cast.py",vendor/"agents.json",vendor/"LICENSE",vendor/"UPSTREAM.md",*vendor.glob("scenes/*.md")]
    for path in [*HERE.glob("*.py"), *(HERE/name for name in ("AGENTS.md","CLAUDE.md","GEMINI.md","README.md","TECHNICAL.md","docs/images/chat-to-notebook.webp")), *(HERE/"browser").glob("*"), HERE/"settings.html", HERE/"Agent-Lab.html", *assets]:
        target=runtime/path.relative_to(HERE)
        if target.resolve()!=path.resolve():
            atomic(target,path.read_bytes())
    atomic(SUPPORT/"data-path.txt",str(root)+"\n")
    write_native(runtime,root)
    if WINDOWS:
        from windows_worker import register_task
        register_task(runtime,root)
    else:
        register_mac(runtime,root)
    print("已注册每 5 分钟、登录后运行的同步任务。")
    print("Obsidian 主库：",cfg.get("vault") or "尚未选定，可修改 config.json 的 vault。")
    print("网页扩展目录：",runtime/"browser")
    print("归档与状态：",root)
    # Report real receipts, including permission and authentication failures.
    subprocess.run([sys.executable,str(runtime/"kbsync.py"),"--root",str(root),"sync","--retry-now"],check=True)


def register_mac(runtime,root):
    agent=HOME/"Library/LaunchAgents"/(LABEL+".plist")
    atomic(agent,plistlib.dumps(agent_plist(runtime,root,sys.executable)))
    domain="gui/"+str(os.getuid())
    exists=subprocess.run(["launchctl","print",domain+"/"+LABEL],capture_output=True).returncode==0
    if exists:
        subprocess.run(["launchctl","bootout",domain+"/"+LABEL],check=True)
    subprocess.run(["launchctl","enable",domain+"/"+LABEL],check=True)
    subprocess.run(["launchctl","bootstrap",domain,str(agent)],check=True)
    subprocess.run(["launchctl","print",domain+"/"+LABEL],stdout=subprocess.DEVNULL,check=True)


def stop():
    root=state_location()
    # Stop scheduled launches before waiting for a previous worker to release its lock.
    if WINDOWS:
        from windows_worker import stop_task
        stop_task()
    else:
        domain="gui/"+str(os.getuid())+"/"+LABEL
        subprocess.run(["launchctl","disable",domain],check=True)
        if subprocess.run(["launchctl","print",domain],capture_output=True).returncode==0:
            subprocess.run(["launchctl","bootout",domain],check=True)
    if (root/"config.json").is_file():
        with config_lock(root):
            cfg=json.loads((root/"config.json").read_bytes())
            cfg["paused"]=True
            atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
    print("定时任务已停用。归档和待传记录已保留。")


def reconnect():
    root=state_location()
    cfg=json.loads((root/"config.json").read_text(encoding="utf-8"))
    feishu=cfg.get("feishu")
    if not feishu:
        sys.exit("尚未配置私人知识库。请参照使用说明设置 feishu。")
    subprocess.run([feishu["cli"],"auth","login","--domain","docs,wiki"],check=True)
    subprocess.run([sys.executable,str(HERE/"kbsync.py"),"--root",str(root),"sync","--retry-now"],check=True)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("action",nargs="?",default="install",choices=["install","stop","settings","once","status","reconnect","creative","design-skill"])
    action=parser.parse_args().action
    if action in {"settings","once","status"}:
        root=state_location()
        new=not (root/"config.json").exists()
        initialize(root)
        if new and (vault:=main_vault()):
            with config_lock(root):
                cfg=json.loads((root/"config.json").read_bytes())
                cfg["vault"]=vault
                atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
        sub={"settings":"settings","once":"sync","status":"status"}[action]
        subprocess.run([sys.executable,"-X","utf8",str(HERE/"kbsync.py"),"--root",str(root),sub],check=True)
    elif action in {"creative","design-skill"}:
        try:
            if action == "design-skill":
                print(creative.install_skill())
            else:
                creative.menu(state_location())
        except (OSError,ValueError) as exc:
            parser.exit(1, f"{exc}\n")
    elif action=="stop":
        stop()
    elif action=="reconnect":
        reconnect()
    else:
        install()
