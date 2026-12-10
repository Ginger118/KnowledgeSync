"""Desktop and headless handoffs for visual collaboration."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import webbrowser
import zlib

from core import CAST_MARKER, HERE, atomic

SKILL = Path(".agents/skills/gemini-design/SKILL.md")
SCENES = ("design", "image")
OUTPUT = {"design": "design.md", "image": "result.png"}
BRIEFS = {
    "design": "请用 Antigravity 完成这次设计或前端任务。结合用户场景说明设计取舍和可验证的改进；涉及实现时把修改留在工作目录，将交付说明写入 design.md。",
    "image": "用 Nano Banana 为下述用途创作一张可直接使用的图片。优先遵循任务中指定的主体、风格、比例与文字。未指定时，让主体占据画面的视觉重心，背景简洁，四周为裁切留出余量，避免额外文字。导出 PNG 原图为 result.png。"
}


def install_skill():
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")
    target = home/"skills/gemini-design/SKILL.md"
    data = (HERE/SKILL).read_bytes()
    if target.exists() and target.read_bytes() != data:
        raise ValueError(f"已有不同版本，请先核对：{target}")
    if not target.exists():
        atomic(target, data)
    return target


def has_agy(root):
    cfg = Path(os.environ.get("AGENT_CAST_CONFIG") or root/"agent-cast/config.json")
    if cfg.is_file():
        member = json.loads(cfg.read_bytes()).get("members", {}).get("antigravity", {})
        if member.get("kind") == "agy" and member.get("cmd"):
            if shutil.which(os.path.expanduser(member["cmd"][0])):
                return True
    return bool(shutil.which("agy") or any(path.is_file() for path in (
        Path.home()/"AppData/Local/Programs/Antigravity/resources/app/bin/agy.cmd",
        Path.home()/".local/bin/agy.exe")))


def open_client(scene):
    if sys.platform == "darwin":
        app = "Gemini" if scene == "image" else "Antigravity"
        return subprocess.run(["open","-a",app],capture_output=True).returncode == 0
    if scene == "image":
        return webbrowser.open("https://gemini.google.com/app")
    if sys.platform == "win32":
        for base in ("LOCALAPPDATA", "ProgramFiles"):
            if base not in os.environ:
                continue
            directory = Path(os.environ[base])
            for exe in (directory/"Programs/Antigravity/Antigravity.exe", directory/"Antigravity/Antigravity.exe"):
                if exe.is_file():
                    os.startfile(str(exe))
                    return True
    return False


def validate_pixels(header, chunks):
    """Validate the compressed scanline sizes, including Adam7 images, in small blocks."""
    width, height, depth, color, compression, filtering, interlaced = struct.unpack(">IIBBBBB", header)
    depths = {0: (1,2,4,8,16), 2: (8,16), 3: (1,2,4,8), 4: (8,16), 6: (8,16)}
    if (not width or not height or depth not in depths.get(color, ()) or compression or filtering
            or interlaced > 1 or width * height > 64_000_000):
        raise ValueError("PNG 尺寸或像素格式不受支持")
    bits = {0:1, 2:3, 3:1, 4:2, 6:4}[color] * depth
    passes = ((0,0,1,1),) if not interlaced else (
        (0,0,8,8), (4,0,8,8), (0,4,4,8), (2,0,4,4), (0,2,2,4), (1,0,2,2), (0,1,1,2))
    expected = 0
    for x, y, dx, dy in passes:
        if x < width and y < height:
            columns = (width - x + dx - 1) // dx
            rows = (height - y + dy - 1) // dy
            expected += rows * (1 + (columns * bits + 7) // 8)
    decoder = zlib.decompressobj()
    actual = 0
    try:
        for compressed in chunks:
            while compressed:
                actual += len(decoder.decompress(compressed, 131072))
                if actual > expected or decoder.unused_data:
                    raise ValueError("PNG 像素数据长度异常")
                compressed = decoder.unconsumed_tail
    except zlib.error as exc:
        raise ValueError("PNG 像素数据损坏") from exc
    if not decoder.eof or expected != actual:
        raise ValueError("PNG 像素数据不完整")
    return width, height


def checked_png(path):
    limit = 32 * 1024 * 1024
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("请选择 32 MiB 以内的 PNG 原图")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("文件不是支持的 PNG 原图")
    pos = 8
    header = None
    chunks = []
    view = memoryview(data)
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + length
        if end+4 > len(data) or zlib.crc32(view[pos+4:end]) != struct.unpack_from(">I", data, end)[0]:
            break
        if header is None:
            if kind != b"IHDR" or length != 13:
                break
            header = view[pos+8:end]
        elif kind == b"IDAT":
            chunks.append(view[pos+8:end])
        elif kind == b"IEND":
            if chunks and length == 0 and end+4 == len(data):
                return data, validate_pixels(header, chunks)
            break
        pos = end+4
    raise ValueError("PNG 数据不完整，请重新下载原图")


def collect_file(folder, scene, source=None):
    name = OUTPUT[scene]
    path = source or folder/"workspace"/name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"等待实际交付文件 {name}")
    if scene == "image":
        data, (width,height) = checked_png(path)
        note = f"图片 {name} · {width} × {height} 像素"
    else:
        if path.stat().st_size > 2*1024*1024:
            raise ValueError("设计说明超过 2 MiB")
        note = path.read_text(encoding="utf-8").strip()
        if not note or "\x00" in note:
            raise ValueError("请交回 UTF-8 纯文本设计说明")
        data = note.encode("utf-8")
    atomic(folder/"deliverables"/name,data)
    return note


def prepare(folder, job):
    brief = f"{CAST_MARKER}{job['id']}]\n{BRIEFS[job['scene']]}\n\n"
    brief += (folder/"original.txt").read_text(encoding="utf-8")
    atomic(folder/"brief.md",brief+"\n")
    return brief


def menu(root):
    """Use the same task and receipt paths as the command-line interface."""
    print("视觉协作\n1  交给 Antigravity 做设计或前端\n2  用 Gemini 的 Nano Banana 生成图片"
          "\n3  交回桌面生成的文件\n4  为当前用户的 Codex 安装设计 Skill\n5  采用已核实的草稿并同步其说明\n回车退出")
    choice = input("选择 > ").strip()
    if not choice:
        return
    if choice == "4":
        print("Skill 已安装到", install_skill())
        return
    if choice not in {"1","2","3","5"}:
        raise ValueError("请选择菜单中的项目")
    from kbsync import initialize
    initialize(root)
    cli = [sys.executable, "-X", "utf8", str(HERE/"kbsync.py"), "--root", str(root), "cast"]
    if choice == "5":
        args = ["accept", input("已检查交付文件，输入要采用的任务编号 > ").strip()]
    elif choice == "3":
        job_id = input("任务编号 > ").strip()
        source = input("交付文件路径（已放入任务工作目录时可留空） > ").strip().strip('"')
        args = ["collect", job_id]
        if source:
            args += ["--file", str(Path(source).expanduser())]
    else:
        scene = "design" if choice == "1" else "image"
        question = input("描述用途、使用者和想要的效果 > ").strip()
        if not question:
            return
        args = ["run", scene, question]
        if scene == "design":
            attachment = input("参考文本或前端源文件路径（可留空） > ").strip().strip('"')
            if attachment:
                args += ["--file", str(Path(attachment).expanduser())]
        if scene == "image" or not has_agy(root):
            args.append("--open")
    result = subprocess.run(cli+args, text=True, encoding="utf-8", stdout=subprocess.PIPE)
    if result.returncode:
        if result.stdout:
            print(result.stdout)
        raise ValueError("协作未完成，可按上面的提示处理")
    received = json.loads(result.stdout)
    job = received[0] if isinstance(received, list) else received
    print("任务编号", job["id"])
    if job["status"] == "handoff":
        print("请把下面的任务单发给对应客户端。", "客户端已打开。" if job.get("opened") else "请手动打开客户端。")
        print(Path(job["brief"]).read_text(encoding="utf-8"))
        print("任务单文件", job["brief"])
        print("工作目录", job["workspace"])
        print("交付文件", job["expected_file"], "。拿到文件后，在本菜单选 3。")
    elif job["status"] == "accepted":
        print("已采用。可在归档面板查看各目标的同步状态。")
    else:
        print("文件已就绪，请打开检查。", root/"cast-jobs"/job["id"]/job["artifact"])
