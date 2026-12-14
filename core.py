from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile
from filelock import file_lock
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CAST_MARKER = "[KnowledgeSync collaboration "
try:
    ZONE = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    ZONE = dt.timezone(dt.timedelta(hours=8), "Asia/Shanghai")
SOURCES = {"ChatGPT", "Codex", "Gemini"}
HERE = Path(__file__).resolve().parent


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def timestamp(value):
    if isinstance(value, (int, float)):
        date = dt.datetime.fromtimestamp(value, tz=dt.timezone.utc)
    else:
        date = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if date.tzinfo is None:
            raise ValueError("输入的日期必须包含时区")
    return date.astimezone(ZONE).isoformat(timespec="microseconds")


def now():
    return timestamp(dt.datetime.now(dt.timezone.utc))


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = out.name
            out.write(data.encode() if isinstance(data, str) else data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def config(root):
    root = Path(root).expanduser().resolve()
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    return root, cfg


def connect(root):
    db = sqlite3.connect(root / "queue.sqlite3", timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript("""
      PRAGMA journal_mode=WAL;
      PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS entries(
        seq INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, source TEXT NOT NULL,
        thread TEXT NOT NULL, mid TEXT NOT NULL, at TEXT NOT NULL,
        role TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS thread_items ON entries(source,thread,mid);
      CREATE INDEX IF NOT EXISTS delivery_order ON entries(source,thread,substr(at,1,10),at,seq);
      CREATE TABLE IF NOT EXISTS done(sink TEXT, uid TEXT, PRIMARY KEY(sink,uid));
      CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT);
      CREATE TABLE IF NOT EXISTS retry(sink TEXT PRIMARY KEY, attempts INTEGER, due REAL, error TEXT);
      CREATE TABLE IF NOT EXISTS remote(k TEXT PRIMARY KEY, doc TEXT, node TEXT);
      CREATE TABLE IF NOT EXISTS input_errors(path TEXT PRIMARY KEY, error TEXT);
      CREATE TABLE IF NOT EXISTS sync_runs(
        id INTEGER PRIMARY KEY, started REAL NOT NULL, duration REAL NOT NULL,
        origin TEXT NOT NULL, outcome TEXT NOT NULL, added INTEGER, pending INTEGER,
        detail TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS peer_versions(
        scope TEXT, rid TEXT, name TEXT, parents TEXT, PRIMARY KEY(scope,rid)
      );
      CREATE TABLE IF NOT EXISTS peer_state(
        scope TEXT, name TEXT, base TEXT, pending TEXT, conflict TEXT, draft TEXT,
        PRIMARY KEY(scope,name)
      );
      CREATE TABLE IF NOT EXISTS health(k TEXT PRIMARY KEY, v TEXT);
    """)
    return db


def lock(root):
    return file_lock(root / "sync.lock")


def config_lock(root):
    return file_lock(root / "config.lock")


def store(db, source, thread, mid, at, role, title, body, since):
    if source not in SOURCES | {"协作"} or role not in {"user", "assistant"} or not thread or not mid:
        raise ValueError("来源、会话、消息标识或角色无效")
    if not isinstance(body, str):
        raise ValueError("消息正文应为文本")
    body = body.strip()
    if not body:
        return
    at = timestamp(at)
    if at[:10] < since:
        return
    if not all(isinstance(v,str) and v.strip() for v in (thread,mid)):
        raise ValueError("会话与消息标识必须是非空字符串")
    uid = digest(json.dumps([source, thread, mid, body], ensure_ascii=False))
    # A second adapter may see the same message later. Preserve its first known date.
    previous = db.execute("SELECT at FROM entries WHERE source=? AND thread=? AND mid=? ORDER BY seq LIMIT 1",
                          (source, thread, mid)).fetchone()
    db.execute("INSERT OR IGNORE INTO entries(uid,source,thread,mid,at,role,title,body) VALUES(?,?,?,?,?,?,?,?)",
               (uid, source, thread, mid, previous[0] if previous else at, role, str(title or source)[:180], body))


def input_packet(db, packet, since):
    if packet.get("source") not in SOURCES:
        raise ValueError("导入来源无效")
    if packet.get("schema") != 1 or not isinstance(packet.get("messages"), list) or not packet["messages"]:
        raise ValueError("需要 schema=1 和非空 messages 列表")
    for m in packet["messages"]:
        store(db, packet["source"], packet["conversation_id"], m["id"], m["at"], m["role"],
              packet.get("title"), m["text"], since)
