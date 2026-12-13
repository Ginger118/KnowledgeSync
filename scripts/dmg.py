"""Make an Apple Silicon app with a relocatable uv-managed CPython, then verify the DMG."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import tempfile
import zipfile

from release import ROOT, build


def call(*args, **kw):
    subprocess.run(args, check=True, **kw)


def runtime(source, dest):
    # A Homebrew or framework install is not relocatable. Require a standalone build.
    standard = source/"lib/python3.13"
    exe = source/"bin/python3.13"
    libs = subprocess.check_output(["otool", "-L", exe], text=True).splitlines()[1:]
    if not (source/"BUILD").is_file() or any(not s.strip().startswith(("/usr/lib/", "/System/")) for s in libs):
        raise ValueError("Use uv-managed standalone CPython 3.13 for arm64")
    (dest/"bin").mkdir(parents=True)
    shutil.copyfile(exe, dest/"bin/python3")
    (dest/"bin/python3").chmod(0o755)
    ignore = shutil.ignore_patterns("site-packages","__pycache__","*.pyc","*.so","config-3.*",
                                    "idlelib","ensurepip","tkinter","turtledemo","test","tests")
    shutil.copytree(standard, dest/"lib/python3.13", ignore=ignore)
    assert (dest/"lib/python3.13/LICENSE.txt").is_file()
    call("codesign","--force","--sign","-",dest/"bin/python3")


def check_worker(app, folder):
    base=app/"Contents/Resources"
    env=dict(os.environ, HOME=str(folder), PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    command=[base/"python/bin/python3","-E","-s","-B","-X","utf8",base/"KnowledgeSync/settings_ui.py"]
    def page(form):
        return subprocess.check_output(command,input=json.dumps(form),text=True,encoding="utf-8",env=env,timeout=30)
    import re
    first=page({"action":"refresh"})
    assert 'data-native="yes"' in first and "编辑计划" in first
    rev=re.search('name="revision" value="([0-9a-f]+)"',first)[1]
    saved=page({"action":"plan","kind":"calendar","at":"10:23","day1":"on","revision":rev})
    assert "每周一 10:23" in saved
    rev=re.search('name="revision" value="([0-9a-f]+)"',saved)[1]
    synced=page({"action":"once","revision":rev})
    assert "手动同步已完成" in synced
    call("codesign","--verify","--deep","--strict",app)


def make_app(path, archive, source, version, temp):
    contents=path/"Contents"
    resources=contents/"Resources"
    binary=contents/"MacOS/KnowledgeSync"
    binary.parent.mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(resources)
    runtime(source,resources/"python")
    info={"CFBundleDisplayName":"KnowledgeSync","CFBundleName":"KnowledgeSync",
          "CFBundleIdentifier":"org.local.knowledge-sync.manager","CFBundleExecutable":"KnowledgeSync",
          "CFBundleVersion":version,"CFBundleShortVersionString":version,"CFBundleIconFile":"AppIcon",
          "CFBundlePackageType":"APPL","CFBundleInfoDictionaryVersion":"6.0","LSMinimumSystemVersion":"13.0",
          "NSHighResolutionCapable":True,"NSPrincipalClass":"NSApplication",
          "NSDocumentsFolderUsageDescription":"读取你选择的对话和收件箱，保存归档笔记。",
          "NSDownloadsFolderUsageDescription":"识别下载的 ChatGPT 导出记录并加入归档。"}
    (contents/"Info.plist").write_bytes(plistlib.dumps(info))
    swift=["xcrun","swiftc","-target","arm64-apple-macosx13.0","-swift-version","5"]
    call(*swift,ROOT/"macos/Manager.swift","-o",binary)
    icon=temp/"AppIcon.iconset"
    icon.mkdir()
    call(*swift,ROOT/"macos/Icon.swift","-o",temp/"icon")
    call(temp/"icon",icon)
    # ICNS is a sequence of big-endian chunks, each holding one lossless rendition.
    def chunk(code, data):
        return struct.pack(">4sI",code.encode(),8+len(data))+data
    entries=[]
    for size, labels in [(16,("icp4","ic11")),(32,("icp5","ic12")),(128,("ic07","ic13")),
                         (256,("ic08","ic14")),(512,("ic09","ic10"))]:
        for suffix,label in zip(("","@2x"),labels):
            entries.append(chunk(label,(icon/f"icon_{size}x{size}{suffix}.png").read_bytes()))
    (resources/"AppIcon.icns").write_bytes(chunk("icns",b"".join(entries)))
    call("xattr","-cr",path)
    call("codesign","--force","--sign","-",path)
    check_worker(path,temp/"clean-home")


def normalize_finder_positions(raw):
    """Remove makehybrid's (-1,-1) icon locations before compressing its HFS+ image.

    A nonempty FinderInfo attribute on an app resource fails strict signature
    verification after a Finder copy. Only touch catalog records of the new
    single-extent image, never a mounted volume, file payload or symlink.
    """
    data=bytearray(raw.read_bytes())
    def number(offset,length=4):
        return int.from_bytes(data[offset:offset+length],"big")
    def require(ok):
        if not ok:
            raise ValueError("Unexpected makehybrid HFS+ layout")
    require(data[1024:1026]==b"PM" and data[1072:1081]==b"Apple_HFS")
    start=number(1032)*512
    header=start+1024
    require(data[header:header+2]==b"H+")
    block=number(header+40)
    fork=header+272   # HFSPlusVolumeHeader.catalogFile
    catalog=start+block*number(fork+16)
    blocks=number(fork+12)
    require(blocks==number(fork+20) and catalog+blocks*block<=len(data))
    size=number(catalog+32,2)
    leaf=number(catalog+24)
    seen=set()
    while leaf:
        require(size>=512 and (leaf+1)*size<=blocks*block and leaf not in seen)
        seen.add(leaf)
        pos=catalog+leaf*size
        require(data[pos+8]==255)
        for i in range(number(pos+10,2)):
            key=pos+number(pos+size-2*(i+1),2)
            record=key+2+number(key,2)
            require(pos+14<=key<record<pos+size)
            if number(record,2) not in (1,2):  # skip catalog thread records
                continue
            info=record+48
            require(info+32<=pos+size)
            if data[info:info+32]==bytes(10)+b"\xff"*4+bytes(18):
                data[info+10:info+14]=bytes(4)
        leaf=number(pos)
    raw.write_bytes(data)


def verify_image(dmg,temp):
    mount=temp/"mount"
    mount.mkdir()
    call("hdiutil","attach","-nobrowse","-readonly","-mountpoint",mount,dmg)
    try:
        assert (mount/"Applications").is_symlink() and (mount/"Applications").resolve()==Path("/Applications").resolve()
        copied=temp/"测试 安装/KnowledgeSync.app"
        copied.parent.mkdir()
        call("ditto",mount/"KnowledgeSync.app",copied)
    finally:
        call("hdiutil","detach",mount)
    check_worker(copied,temp/"new-home")
    call(copied/"Contents/MacOS/KnowledgeSync","--check-interface",timeout=60)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--python-home",type=Path,required=True)
    parser.add_argument("--out",type=Path,default=ROOT/"dist")
    parser.add_argument("--mount-test",action="store_true")
    parser.add_argument("--app-only",action="store_true")
    args=parser.parse_args()
    if platform.system()!="Darwin" or platform.machine()!="arm64":
        raise SystemExit("Build this disk image on Apple Silicon")
    out=args.out.resolve()
    archive=build("macOS",out)
    version=(ROOT/"VERSION").read_text().strip()
    dmg=out/f"KnowledgeSync-{version}-macOS-arm64.dmg"
    with tempfile.TemporaryDirectory() as t:
        temp=Path(t)
        stage=temp/"stage"
        app=stage/"KnowledgeSync.app"
        make_app(app,archive,args.python_home.resolve(),version,temp)
        if args.app_only:
            shutil.copytree(app,out/app.name)
            return
        (stage/"Applications").symlink_to("/Applications")
        # A single HFS+ partition can be authored without a writable disk mount.
        raw=temp/"raw.dmg"
        call("hdiutil","makehybrid","-hfs","-hfs-volume-name","KnowledgeSync","-o",raw,stage)
        normalize_finder_positions(raw)
        call("hdiutil","convert",raw,"-format","UDZO","-ov","-o",dmg)
        call("hdiutil","verify",dmg)
        if args.mount_test:
            verify_image(dmg,temp)
    print(dmg)


if __name__=="__main__":
    main()
