"""Opt-in replication of archive notes through a private, eventually consistent folder.

Only immutable, content-addressed revisions cross devices. All mutable state,
including unconfirmed conflicts, stays inside the local queue database.
"""
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from core import atomic, digest, now

LIMIT = 1024 * 1024
ID = re.compile(r"[a-f0-9]{64}")
EXTENSIONS = (".md", ".txt")
RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])($|\.)", re.I)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def paths(root, cfg):
    vault = Path(cfg["vault"]).expanduser().resolve() if cfg.get("vault") else root/"Obsidian"
    shared = Path(cfg["exchange"]).expanduser()
    if not shared.is_absolute():
        raise ValueError("请填写私有交换目录的绝对路径")
    shared = shared.resolve()
    for other in [vault, root.resolve(), *(Path(d).expanduser().resolve() for d in cfg.get("import_dirs", []))]:
        if other == shared or other in shared.parents or shared in other.parents:
            raise ValueError("交换目录须与笔记库、数据目录和收件箱分开")
    return vault, shared, digest(encode([str(vault), str(shared)]))


def check_name(name):
    if not isinstance(name, str) or len(name)>450 or not name.lower().endswith(EXTENSIONS):
        raise ValueError("不支持的笔记路径")
    for part in name.split("/"):
        if (not part or part.startswith(".") or part.endswith((" ", ".")) or
                re.search(r'[<>:"\\|?*\x00-\x1f]', part) or RESERVED.match(part)):
            raise ValueError("笔记名无法跨平台使用")
    return unicodedata.normalize("NFC", name).casefold()


def safe(base, name):
    target = base
    for part in name.split("/"):
        target = target/part
        try:
            info = target.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C):
            raise ValueError("请移除路径中的符号链接或目录联接")
    return target


def read(path, limit=LIMIT):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size>limit:
        raise ValueError("仅支持不超过 1 MiB 的普通文本笔记")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    if len(data)>limit or b"\0" in data:
        raise ValueError("笔记过大或含二进制内容")
    return data.decode("utf-8")


def validate_text(text):
    if not isinstance(text, str) or "\0" in text or len(text.encode())>LIMIT:
        raise ValueError("请使用不超过 1 MiB 的 UTF-8 文本")


def unpack(folder, rid):
    if not ID.fullmatch(rid):
        raise ValueError("版本编号无效")
    raw = read(safe(folder, rid+".json"), 7*LIMIT)
    if raw is None or digest(raw)!=rid:
        raise ValueError("版本文件不完整，等待网盘重新同步")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj)!={"name","parents","device","time","text","schema"} or obj["schema"]!=1:
        raise ValueError("不支持的版本文件")
    check_name(obj["name"])
    validate_text(obj["text"])
    for key in ("device","time"):
        if not isinstance(obj[key],str) or len(obj[key])>64:
            raise ValueError("版本信息无效")
    parents = obj["parents"]
    if not isinstance(parents,list) or len(parents)>256 or any(
            not isinstance(i,str) or not ID.fullmatch(i) for i in parents):
        raise ValueError("父版本无效")
    return obj


def inventory(folder, db, scope):
    # Cache verified edges. A delayed parent never becomes an independent head.
    known = {r[0]:(r[1],json.loads(r[2])) for r in db.execute(
        "SELECT rid,name,parents FROM peer_versions WHERE scope=?", (scope,))}
    present = set()
    with db:
        for file in folder.iterdir():
            if file.suffix!=".json" or not ID.fullmatch(file.stem):
                continue
            rid = file.stem
            present.add(rid)
            if rid not in known:
                obj = unpack(folder,rid)
                known[rid] = obj["name"],obj["parents"]
                db.execute("INSERT INTO peer_versions VALUES(?,?,?,?)",
                           (scope,rid,obj["name"],encode(obj["parents"])))
    groups = defaultdict(set)
    missing = set()
    for rid,(name,parents) in known.items():
        groups[name].add(rid)
        if rid not in present or any(p not in known or known[p][0]!=name for p in parents):
            missing.add(name)
    for name,parents in known.values():
        groups[name].difference_update(parents)
    return groups, missing


def local_files(directory):
    if not directory.exists():
        return
    def fail(exc):
        raise exc
    for path, dirs, files in os.walk(directory, onerror=fail):
        dirs[:] = [part for part in dirs if not part.startswith(".")]
        for part in dirs:
            safe(Path(path),part)
        for file in files:
            if not file.startswith(".") and file.lower().endswith(EXTENSIONS):
                yield (Path(path)/file).relative_to(directory).as_posix()


def checksum(text):
    return None if text is None else digest(text)


def finish(db, key, path, folder, op):
    """Idempotent redo after a crash at either replace or before the receipt."""
    if "revision" in op:
        obj = op["revision"]
        raw = encode(obj)
        rid = digest(raw)
        dest = safe(folder,rid+".json")
        if not dest.exists():
            atomic(dest,raw)
        unpack(folder,rid)
        with db:
            db.execute("INSERT OR IGNORE INTO peer_versions VALUES(?,?,?,?)",
                       (key[0],rid,key[1],encode(obj["parents"])))
    current = read(path)
    if current!=op["text"]:
        if checksum(current)!=op["before"]:
            # The editor changed the file outside our lock. Leave the old base
            # intact so the next comparison sees both branches.
            with db:
                db.execute("UPDATE peer_state SET pending=NULL WHERE scope=? AND name=?",key)
            raise ValueError("笔记在写入时发生变化，请再次同步并核对")
        atomic(path,op["text"])
    with db:
        db.execute("""UPDATE peer_state SET base=?,pending=NULL,conflict=NULL,draft=NULL
                      WHERE scope=? AND name=?""",(digest(op["text"]),*key))


def apply(root, db, key, path, folder, local, text, heads, device=None):
    validate_text(text)
    if local is not None and local!=text:
        atomic(root/"backups"/"devices"/digest(key[1])/(digest(local)+".txt"),local)
    op = {"before":checksum(local),"text":text}
    if device is not None:
        if len(heads)>256:
            raise ValueError("并行版本过多，请检查交换目录")
        op["revision"] = dict(schema=1,name=key[1],parents=sorted(heads),text=text,
                              device=device,time=now())
    if read(path)!=local:
        raise ValueError("笔记刚刚被编辑，请重新同步")
    with db:
        db.execute("UPDATE peer_state SET pending=? WHERE scope=? AND name=?",(encode(op),*key))
    finish(db,key,path,folder,op)


def conflicts(db, scope):
    return db.execute("""SELECT name,conflict,draft FROM peer_state WHERE scope=?
                         AND conflict IS NOT NULL ORDER BY name""",(scope,))


def status(root,cfg,db):
    if not cfg.get("exchange"):
        return None
    scope = paths(root,cfg)[2]
    row = db.execute("""SELECT count(*),count(conflict),count(pending) FROM peer_state
                        WHERE scope=?""",(scope,)).fetchone()
    err = db.execute("SELECT v FROM health WHERE k=?",("peer_error_"+scope,)).fetchone()
    return dict(files=row[0],conflicts=row[1],pending=row[2],error=err[0] if err else "")


def synchronize(root,cfg,db,decision=None):
    vault, shared, scope = paths(root,cfg)
    if not shared.is_dir() or not vault.is_dir():
        raise ValueError("交换目录或笔记库离线，恢复连接后请再次同步")
    folder = safe(shared,"KnowledgeSync-v1")
    folder.mkdir(exist_ok=True)
    directory = safe(vault,"归档笔记/AI 对话")
    device = cfg["device"]
    errors = []
    blocked = set()
    jobs = db.execute("SELECT name,pending FROM peer_state WHERE scope=? AND pending IS NOT NULL",
                      (scope,)).fetchall()
    for name,raw in jobs:
        try:
            check_name(name)
            finish(db,(scope,name),safe(directory,name),folder,json.loads(raw))
        except (ValueError,OSError) as exc:
            blocked.add(name)
            errors.append(f"{name} · {exc}")
    groups, missing = inventory(folder,db,scope)
    names = set(groups).union(local_files(directory))
    aliases = {}
    for name in sorted(names):
        try:
            alias = check_name(name)
            if alias in aliases:
                blocked.update([name,aliases[alias]])
                errors.append(f"请统一大小写和字符形式 · {name}")
            aliases[alias] = name
        except ValueError as exc:
            blocked.add(name)
            errors.append(f"{name} · {exc}")
    if decision:
        name = decision["name"]
        if name not in names or name in blocked:
            raise ValueError("文件状态已改变，请重新同步")
        names = {name}
    for name in sorted(names-blocked):
        key = (scope,name)
        try:
            if name in missing:
                raise ValueError("等待网盘补齐版本历史")
            path = safe(directory,name)
            local = read(path)
            heads = sorted(groups[name])
            remote = {rid:unpack(folder,rid) for rid in heads}
            with db:
                db.execute("INSERT OR IGNORE INTO peer_state(scope,name) VALUES(?,?)",key)
            base,previous = db.execute("SELECT base,conflict FROM peer_state WHERE scope=? AND name=?",key).fetchone()
            token = digest(encode([name,checksum(local),heads]))
            if decision:
                if not previous or token!=decision["token"] or token!=json.loads(previous)["token"]:
                    raise ValueError("版本已变化，合并稿已暂存。请再次同步并核对新版本")
                choice = decision["choice"]
                if choice=="local" and local is not None:
                    text = local
                elif choice in remote:
                    text = remote[choice]["text"]
                elif choice=="edited":
                    text = decision["merged"].replace("\r\n","\n")
                else:
                    raise ValueError("请选择要保留的版本")
                apply(root,db,key,path,folder,local,text,heads,device)
                return
            values = {obj["text"] for obj in remote.values()}
            if len(values)==1 and local in values:
                with db:
                    db.execute("""UPDATE peer_state SET base=?,conflict=NULL,draft=NULL
                                  WHERE scope=? AND name=?""",(digest(local),*key))
            elif len(values)==1 and ((local is None and not previous) or
                                     (local is not None and checksum(local)==base)):
                apply(root,db,key,path,folder,local,values.pop(),heads)
            elif not previous and (not values or (len(values)==1 and digest(next(iter(values)))==base)):
                apply(root,db,key,path,folder,local,local,heads,device)
            else:
                item = dict(local=local,remote=remote,token=token)
                with db:
                    db.execute("UPDATE peer_state SET conflict=? WHERE scope=? AND name=?",(encode(item),*key))
        except (ValueError,OSError) as exc:
            if decision:
                raise
            errors.append(f"{name} · {exc}")
    if errors:
        raise ValueError(f"{len(errors)} 项需检查 · {errors[0]}")


def run(root,cfg,db):
    if not cfg.get("exchange"):
        return
    scope = paths(root,cfg)[2]
    error = ""
    try:
        if cfg.get("route")=="feishu":
            raise ValueError("仅飞书路线已暂停多设备同步，请核对同步设置")
        synchronize(root,cfg,db)
    except (ValueError,OSError,RecursionError) as exc:
        error = str(exc)
    with db:
        db.execute("INSERT OR REPLACE INTO health VALUES(?,?)",("peer_error_"+scope,error))
