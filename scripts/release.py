"""Build Mac/Windows distributions with their launchers."""
import argparse
import hashlib
from pathlib import Path
import re
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def build(platform,out):
    version=(ROOT/"VERSION").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+",version):
        raise ValueError("Invalid VERSION")
    shared=["VERSION","PUBLISHING.md","README.md","TECHNICAL.md","docs/images/chat-to-notebook.webp","RELEASE.md","AGENTS.md","GEMINI.md","CLAUDE.md","settings.html","Agent-Lab.html",
            "creative.py",".agents/skills/gemini-design/SKILL.md","core.py","collaborate.py","dashboard.py","filelock.py","install.py","kbsync.py","native.py",
            "peers.py","peer_ui.py","check_devices.py","publish.py","routes.py","schedule.py","settings_ui.py","sinks.py","sources.py","browser/capture.js","browser/worker.js",
            "browser/manifest.json","drive/GeminiDrive.gs","vendor/agent_cast/LICENSE","vendor/agent_cast/UPSTREAM.md",
            "vendor/agent_cast/agents.json","vendor/agent_cast/cast.py"]
    shared += [f"vendor/agent_cast/scenes/{s}.md" for s in ["plan","check","work","review","ask"]]
    extra={"macOS":["Creative.command","Install.command","Stop.command","Settings.command","Connect-Feishu.command"],
           "Windows":["KnowledgeSync.cmd","Start-Windows.cmd","Check-Windows.cmd","windows_worker.py","windows_manager.py"]}[platform]
    out.mkdir(parents=True,exist_ok=True)
    dest=out/f"KnowledgeSync-{version}-{platform}.zip"
    with zipfile.ZipFile(dest,"w",zipfile.ZIP_DEFLATED) as archive:
        if platform == "Windows":
            from win_runtime import bundle
            bundle(archive)
        for rel in sorted(shared+extra):
            data=(ROOT/rel).read_bytes()
            # Uniform text bytes on Git checkouts with or without core.autocrlf.
            if not rel.endswith(".webp"):
                data=data.replace(b"\r\n",b"\n")
            if rel.endswith(".cmd"):
                data=data.replace(b"\n",b"\r\n")
            entry=zipfile.ZipInfo("KnowledgeSync/"+rel)
            entry.create_system=3
            entry.external_attr=(0o100755 if rel.endswith(".command") else 0o100644)<<16
            archive.writestr(entry,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    with zipfile.ZipFile(dest) as archive:
        if archive.testzip():
            raise ValueError("Invalid archive")
    print(hashlib.sha256(dest.read_bytes()).hexdigest()+"  "+dest.name)
    return dest


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("platform",choices=["macOS","Windows","all"])
    parser.add_argument("--out",type=Path,default=ROOT/"dist")
    args=parser.parse_args()
    for platform in ["macOS","Windows"] if args.platform=="all" else [args.platform]:
        build(platform,args.out)
