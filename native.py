#!/usr/bin/env python3
import json
import os
import struct
import sys
from pathlib import Path

from core import config, connect, input_packet, now


def main():
    os.umask(0o077)
    if os.name=="nt":
        import msvcrt
        for stream in (sys.stdin,sys.stdout):
            msvcrt.setmode(stream.fileno(),os.O_BINARY)
    ok = False
    try:
        length = struct.unpack("=I",sys.stdin.buffer.read(4))[0]
        if not 0<length<=32*1024*1024:
            raise ValueError("packet size")
        packet = json.loads(sys.stdin.buffer.read(length))
        path=Path(sys.argv[1]) if len(sys.argv)>1 else Path((Path(__file__).resolve().parents[1]/"data-path.txt").read_text(encoding="utf-8").strip())
        root,cfg = config(path)
        if packet.get("source") not in {"Gemini","ChatGPT"}:
            raise ValueError("source")
        db=connect(root)
        try:
            with db:
                input_packet(db,packet,cfg["start_day"])
                db.execute("INSERT OR REPLACE INTO health VALUES(?,?)",("browser_last_"+packet["source"],now()))
        finally:
            db.close()
        ok=True
    except (OSError,ValueError,KeyError,TypeError,IndexError,struct.error):
        pass
    reply=json.dumps({"ok":ok}).encode()
    sys.stdout.buffer.write(struct.pack("=I",len(reply))+reply)
    sys.stdout.buffer.flush()


if __name__=="__main__":
    main()
