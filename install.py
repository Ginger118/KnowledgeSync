"""Per-user application installation and on-demand controls."""
import base64
import hashlib
import json
import os
import plistlib
import shlex
import time
import subprocess
import sys
from pathlib import Path

import creative
from core import HERE, atomic, config, config_lock, file_lock
from schedule import DEFAULT, describe, mac_trigger, schedule_of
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


def agent_plist(runtime,root,interpreter,plan=DEFAULT):
    return {"Label":LABEL,"ProgramArguments":[interpreter,"-B",str(runtime/"kbsync.py"),"--root",str(root),"sync","--native"],
            **mac_trigger(plan),"ProcessType":"Background",
            "StandardOutPath":"/dev/null","StandardErrorPath":str(root/"worker-error.log")}


def deploy(root):
    runtime=SUPPORT/"app"
    runtime.mkdir(parents=True,exist_ok=True)
    vendor=HERE/"vendor/agent_cast"
    assets=[HERE/creative.SKILL,vendor/"cast.py",vendor/"agents.json",vendor/"LICENSE",vendor/"UPSTREAM.md",*vendor.glob("scenes/*.md")]
    for path in [*HERE.glob("*.py"), *(HERE/name for name in ("VERSION","AGENTS.md","CLAUDE.md","GEMINI.md","README.md","TECHNICAL.md","docs/images/chat-to-notebook.webp")), *(HERE/"browser").glob("*"), HERE/"settings.html", HERE/"Agent-Lab.html", *assets]:
        target=runtime/path.relative_to(HERE)
        if target.resolve()!=path.resolve():
            atomic(target,path.read_bytes())
    if WINDOWS and (HERE/"runtime/python.exe").is_file():
        for source in (HERE/"runtime").iterdir():
            if source.is_file():
                dest = runtime/"runtime"/source.name
                data = source.read_bytes()
                if not dest.exists() or dest.read_bytes() != data:
                    atomic(dest,data)
    atomic(SUPPORT/"data-path.txt",str(root)+"\n")
    write_native(runtime,root)
    if WINDOWS and runtime.resolve()!=HERE:
        owner=SUPPORT/"setup-owner.txt"
        if (HERE/"unins000.exe").is_file():
            atomic(owner,str(HERE))
        else:
            owner.unlink(missing_ok=True)
    return runtime


def registered():
    if WINDOWS:
        from windows_worker import task_enabled
        return task_enabled()
    if sys.platform != "darwin":
        return False
    name = f"gui/{os.getuid()}/{LABEL}"
    return subprocess.run(["launchctl","print",name],capture_output=True,timeout=5).returncode==0


def register_mac(runtime,root,plan=DEFAULT):
    agent=HOME/"Library/LaunchAgents"/(LABEL+".plist")
    domain="gui/"+str(os.getuid())
    if registered():
        subprocess.run(["launchctl","bootout",domain+"/"+LABEL],check=True,timeout=15)
    atomic(agent,plistlib.dumps(agent_plist(runtime,root,sys.executable,plan)))
    subprocess.run(["launchctl","enable",domain+"/"+LABEL],check=True,timeout=10)
    subprocess.run(["launchctl","bootstrap",domain,str(agent)],check=True,timeout=15)
    if not registered():
        raise RuntimeError("macOS 未能加载计划，请检查登录项和后台活动权限")


def register(runtime,root,plan):
    if WINDOWS:
        from windows_worker import register_task
        register_task(runtime,root,plan)
    else:
        register_mac(runtime,root,plan)


def disable():
    if WINDOWS:
        from windows_worker import stop_task
        stop_task()
    elif sys.platform == "darwin":
        domain="gui/"+str(os.getuid())+"/"+LABEL
        subprocess.run(["launchctl","disable",domain],check=True,timeout=10)
        if registered():
            subprocess.run(["launchctl","bootout",domain],check=True,timeout=15)
    if registered():
        raise RuntimeError("系统任务仍在运行，请检查系统权限后重试")


def change_schedule(root,enabled,plan=None,expected=None,*,detect_vault=False):
    """Hold the worker lock across OS registration and the config commit.
    A RunAtLoad process waits for the new configuration before scanning.
    """
    with file_lock(root/"sync.lock",wait=False), config_lock(root):
        _,cfg=config(root)
        if expected is not None and cfg != expected:
            raise ValueError("配置已在其他窗口更新，请刷新")
        previous=schedule_of(cfg)
        plan=plan or previous
        active=registered()
        if active and state_location().resolve()!=root.resolve():
            raise ValueError("当前系统任务使用其他数据目录，请从已安装的管理器修改")
        if enabled:
            if sys.platform == "darwin" and sys.executable.startswith(("/Volumes/", "/private/var/folders/")) and ".app/" in sys.executable:
                raise ValueError("请先把 KnowledgeSync 拖到「应用程序」，从那里打开再启用计划")
            if detect_vault and not cfg.get("vault_explicit"):
                cfg["vault"]=cfg.get("vault") or main_vault()
            deploy(root)
        try:
            if enabled:
                register(SUPPORT/"app",root,plan)
                cfg["scheduled_at"]=time.time()
            else:
                disable()
            cfg.update(paused=not enabled,schedule=plan)
            atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
        except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
            try:
                if active:
                    register(SUPPORT/"app",root,previous)
                elif enabled:
                    disable()
            except (OSError,RuntimeError,subprocess.SubprocessError) as rollback:
                raise RuntimeError("系统计划更新失败，未能恢复原计划，请刷新并检查系统任务") from rollback
            raise RuntimeError("系统未接受新计划，已保留原设置。请检查后台任务权限") from exc


def install():
    os.umask(0o077)
    root=state_location()
    initialize(root)
    change_schedule(root,True,detect_vault=True)
    _,cfg=config(root)
    print("已注册同步任务，"+describe(schedule_of(cfg))+"。")
    print("Obsidian 主库：",cfg.get("vault") or "尚未选定，可在同步设置中修改。")
    print("网页扩展目录：",SUPPORT/"app/browser")
    print("归档与状态：",root)


def stop():
    root=state_location()
    if (root/"config.json").is_file():
        change_schedule(root,False)
    else:
        disable()
    print("定时任务已停用。归档和待传记录已保留。")


def prepare():
    root=state_location()
    new=not (root/"config.json").exists()
    initialize(root)
    if new and (vault:=main_vault()):
        with config_lock(root):
            _,cfg=config(root)
            cfg["vault"]=vault
            atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
    return root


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
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    action=args.action
    if action in {"settings","once","status"}:
        root=prepare()
        sub={"settings":"settings","once":"sync","status":"status"}[action]
        subprocess.run([sys.executable,"-X","utf8",str(HERE/"kbsync.py"),"--root",str(root),sub,
                        *(["--manual"] if action=="once" else []),
                        *(["--no-browser"] if action=="settings" and args.no_browser else [])],check=True)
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
