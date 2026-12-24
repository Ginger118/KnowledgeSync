#!/usr/bin/env python3
from __future__ import annotations

import argparse
import itertools
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import collaborate
import peers
import publish
from core import SOURCES, atomic, config, config_lock, connect, digest, input_packet, lock, now
from dashboard import dashboard
from routes import ROUTES, route_of, sinks_for
from sinks import group_key
from sources import scan


def discover_feishu():
    roots = sorted((Path.home()/"Documents/Codex").glob("*/*/outputs/knowledge-index.json"))
    matches = []
    for index in roots:
        cli = index.parents[1]/"work/feishu-tools.sh"
        if not cli.is_file():
            continue
        try:
            dest = json.loads(index.read_text(encoding="utf-8"))["destination"]
            if dest.get("name")=="项目与学习知识库" and dest.get("node_token") and dest.get("space_id"):
                matches.append({"cli":str(cli),"space":str(dest["space_id"]),"parent":dest["node_token"]})
        except (OSError, ValueError, KeyError):
            pass
    return matches[0] if len(matches)==1 else None


def discover_drive():
    return [str(p) for p in (Path.home()/"Library/CloudStorage").glob("GoogleDrive-*/*/Gemini-Feishu-Inbox") if p.is_dir()]


def initialize(root):
    root.mkdir(exist_ok=True,parents=True,mode=0o700)
    (root/"inbox").mkdir(exist_ok=True)
    (root/"Obsidian").mkdir(exist_ok=True)
    if not (root/"config.json").exists():
        cfg = {"schema":1,"product":"personal-knowledge-sync","start_day":now()[:10],"route":"obsidian",
               "vault":None,"feishu":discover_feishu(),"import_dirs":discover_drive()}
        atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
    db = connect(root)
    db.close()


def pending(db,sink,requires=None):
    return db.execute("""SELECT e.* FROM entries e WHERE NOT EXISTS
        (SELECT 1 FROM done d WHERE d.sink=? AND e.uid=d.uid)
        AND (? IS NULL OR EXISTS (SELECT 1 FROM done d WHERE d.sink=? AND e.uid=d.uid))
        ORDER BY e.source,e.thread,substr(e.at,1,10),e.at,e.seq""",(sink,requires,requires))


def dispatch(db, sinks, force=False, active=None):
    for sink, send in sinks.items():
        backoff = db.execute("SELECT * FROM retry WHERE sink=?",(sink,)).fetchone()
        if backoff and backoff["due"]>time.time() and not force:
            continue
        groups = itertools.groupby(pending(db,sink,getattr(send,"requires",None)),key=group_key)
        failures = []
        for group, rows in groups:
            try:
                while part := list(itertools.islice(rows,40)):
                    if active and not active():
                        return
                    send(db,group,part)
                    with db:
                        db.executemany("INSERT OR IGNORE INTO done VALUES(?,?)",[(sink,r["uid"]) for r in part])
            except (OSError,RuntimeError,ValueError,KeyError,subprocess.TimeoutExpired) as ex:
                failures.append(str(ex) if isinstance(ex,RuntimeError) else type(ex).__name__)
                if sink.startswith("feishu:"):
                    break
        with db:
            if failures:
                attempts = (backoff["attempts"] if backoff else 0)+1
                delay = min(3600,60*2**min(attempts-1,6))
                db.execute("INSERT OR REPLACE INTO retry VALUES(?,?,?,?)",
                           (sink,attempts,time.time()+delay,failures[0]))
            else:
                db.execute("DELETE FROM retry WHERE sink=?",(sink,))


def status(root,cfg,db):
    mode=route_of(cfg)
    result = {"route":mode,"paused":bool(cfg.get("paused")),"start_day":cfg["start_day"],"last_run":None,"messages":{},"sinks":{},
              "source_errors":db.execute("SELECT count(*) FROM input_errors").fetchone()[0]}
    if mode!="feishu":
        result["notes_directory"]=str(Path(cfg["vault"]).expanduser().resolve() if cfg.get("vault") else root/"Obsidian")
    result.update(dict(db.execute("SELECT k,v FROM health WHERE k NOT GLOB 'peer_error_*'")))
    result["devices"]=peers.status(root,cfg,db)
    result["offline_import_dirs"]=[str(p) for p in cfg.get("import_dirs",[]) if not Path(p).expanduser().is_dir()]
    result["latest_message_at"]=dict(db.execute("SELECT source,MAX(at) FROM entries GROUP BY source"))

    for s,n in db.execute("SELECT source,count(*) FROM entries GROUP BY source"):
        result["messages"][s] = n
    for key in sinks_for(root,cfg):
        r=db.execute("SELECT attempts,due,error FROM retry WHERE sink=?",(key,)).fetchone()
        count=db.execute("SELECT COUNT(*) FROM done WHERE sink=?",(key,)).fetchone()[0]
        result["sinks"][key.split(":")[0]]={"delivered":count,"pending":sum(result["messages"].values())-count,
                                          "error":r["error"] if r else None,"next_retry_unix":round(r["due"]) if r else None}
    if not cfg.get("vault") and mode=="parallel":
        result["sinks"]["obsidian_main"] = {"state":"等待本机安装；独立 Obsidian 归档可用"}
    if not cfg.get("feishu") and mode!="obsidian":
        result["sinks"]["feishu"] = {"state":"等待配置私人知识库","pending":sum(result["messages"].values())}
    if mode=="relay":
        destinations=sinks_for(root,cfg)
        name,mirror=next((k,v) for k,v in destinations.items() if hasattr(v,"requires"))
        waiting=db.execute("""SELECT COUNT(*) FROM entries e WHERE NOT EXISTS
            (SELECT 1 FROM done WHERE sink=? AND uid=e.uid) AND NOT EXISTS
            (SELECT 1 FROM done WHERE sink=? AND uid=e.uid)""",(name,mirror.requires)).fetchone()[0]
        result["sinks"][name.split(":")[0]]["waiting_for_feishu"]=waiting
    if "native_last_run" in result:
        result["native_age_seconds"]=round(time.time()-float(result["native_last_run"]))
    return result


def run(root, cfg, db, force=False, native=False, *, manual=False, expected=None):
    # An explicit one-off from the manager never alters the background schedule.
    from filelock import file_lock
    with file_lock(root / "sync.lock", wait=not manual):
        with config_lock(root):
            _,cfg=config(root)
            if expected is not None and expected != cfg:
                raise ValueError("配置已在其他窗口更新，请刷新")
            stamp=(root/"config.json").stat().st_mtime_ns
        if cfg.get("paused") and not manual:
            return status(root,cfg,db)
        started, tick = time.time(), time.monotonic()
        before = db.execute("SELECT count(*) FROM entries").fetchone()[0]
        origin = "定时" if native else "手动"
        def record(outcome, detail="", pending=None):
            with db:
                added = db.execute("SELECT count(*) FROM entries").fetchone()[0] - before
                db.execute("""INSERT INTO sync_runs(started,duration,origin,outcome,added,pending,detail)
                              VALUES(?,?,?,?,?,?,?)""", (started,time.monotonic()-tick,origin,outcome,
                                                         added,pending,detail))
                db.execute("DELETE FROM sync_runs WHERE id <= (SELECT MAX(id)-100 FROM sync_runs)")
        try:
            active = lambda: (root/"config.json").stat().st_mtime_ns == stamp
            scan(root,cfg,db)
            dispatch(db,sinks_for(root,cfg),force,active)
            if active():
                peers.run(root,cfg,db)
            with db:
                db.execute("INSERT OR REPLACE INTO health VALUES('last_run',?)",(now(),))
                if native:
                    db.execute("INSERT OR REPLACE INTO health VALUES('native_last_run',?)",(str(started),))
            result = status(root,config(root)[1],db)
            atomic(root/"status.json",json.dumps(result,ensure_ascii=False,indent=2)+"\n")
            dashboard(root,db,result)
            targets = result["sinks"].values()
            waiting = sum(s.get("pending",0) for s in targets)
            issues = []
            if result["devices"]:
                if result["devices"]["error"]:
                    issues.append("多设备同步异常")
                if result["devices"]["conflicts"]:
                    issues.append("文件冲突待处理")
            if not active():
                issues.append("设置已更改")
            if result["source_errors"]:
                issues.append("来源解析异常")
            if result["offline_import_dirs"]:
                issues.append("收件箱离线")
            if any(s.get("error") for s in targets):
                issues.append("投递失败")
            if result["route"] != "obsidian" and not cfg.get("feishu"):
                issues.append("飞书未连接")
            record("需检查" if issues else "待传" if waiting else "已完成"," · ".join(issues),waiting)
            return result
        except Exception as exc:
            db.rollback()
            record("失败",type(exc).__name__)
            raise


def export_events(db, after, limit, source=None):
    if after<0 or not 1<=limit<=10000:
        raise ValueError("after 至少为 0，limit 取 1 至 10000")
    query="SELECT seq,uid,source,thread AS conversation_id,mid AS message_id,at,role,title,body AS text FROM entries WHERE seq>?"
    args=[after]
    if source:
        query+=" AND source=?"
        args.append(source)
    yield from db.execute(query+" ORDER BY seq LIMIT ?",[*args,limit])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="三端 AI 对话归档")
    parser.add_argument("--root",type=Path,default=Path(__file__).resolve().parent.parent/"KnowledgeData")
    sub=parser.add_subparsers(dest="cmd",required=True)
    collaborate.add_commands(sub)
    publish.add_command(sub)
    sub.add_parser("init")
    sync=sub.add_parser("sync")
    sync.add_argument("--retry-now",action="store_true")
    sync.add_argument("--manual",action="store_true",help=argparse.SUPPRESS)
    sync.add_argument("--native",action="store_true",help=argparse.SUPPRESS)
    sub.add_parser("status")
    route=sub.add_parser("route",help="查看或切换同步路线")
    route.add_argument("mode",nargs="?",choices=sorted(ROUTES))
    panel=sub.add_parser("settings",help="打开临时本机路线设置面板")
    panel.add_argument("--no-browser",action="store_true")
    exp=sub.add_parser("export",help="按本地游标导出 UTF-8 JSON Lines")
    exp.add_argument("--after",type=int,default=0)
    exp.add_argument("--limit",type=int,default=1000)
    exp.add_argument("--source",choices=sorted(SOURCES | {"协作"}))
    inp=sub.add_parser("import")
    inp.add_argument("file",help="schema=1 JSON 或 -（标准输入）")
    args=parser.parse_args()
    root=args.root.expanduser().resolve()
    if args.cmd=="publish":
        return publish.main(root, args)
    if args.cmd=="init":
        initialize(root)
        return
    root,cfg=config(root)
    if args.cmd=="route":
        if args.mode:
            with config_lock(root):
                _,cfg=config(root)
                if args.mode=="feishu" and cfg.get("exchange"):
                    parser.error("请先在同步设置中清空多设备交换目录，再改为仅飞书")
                cfg["route"]=args.mode
                atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
        print(route_of(cfg))
        return
    if args.cmd=="settings":
        from settings_ui import serve
        serve(root,open_browser=not args.no_browser)
        return
    db=connect(root)
    try:
        if args.cmd=="cast":
            try:
                out=collaborate.command(root,db,args)
                if args.action=="accept":
                    run(root,cfg,db)
                elif args.action in {"run","resume","retry","collect"}:
                    dashboard(root,db,status(root,cfg,db))
            except (ValueError,OSError) as exc:
                parser.exit(1, f"{exc}\n")
            if isinstance(out,str):
                print(out)
                return
            if args.action=="run" and any(r["error"] for r in out):
                print(json.dumps(out,ensure_ascii=False,indent=2))
                raise SystemExit(1)
        elif args.cmd=="sync":
            out=run(root,cfg,db,args.retry_now,args.native,manual=args.manual and not args.native)
        elif args.cmd=="export":
            for row in export_events(db,args.after,args.limit,args.source):
                print(json.dumps(dict(row),ensure_ascii=False))
            return
        elif args.cmd=="import":
            payload=json.load(sys.stdin) if args.file=="-" else json.loads(Path(args.file).read_bytes())
            with lock(root), db:
                input_packet(db,payload,cfg["start_day"])
            out=run(root,cfg,db)
        else:
            out=status(root,cfg,db)
        print(json.dumps(out,ensure_ascii=False,indent=2))
    finally:
        db.close()


if __name__=="__main__":
    main()
