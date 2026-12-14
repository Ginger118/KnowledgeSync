"""Shared task manager for the native Mac pipe and short-lived ZIP loopback session."""
from datetime import datetime
import hashlib
import sqlite3
import subprocess
from schedule import DAYS, describe, next_run, parse_schedule, schedule_of
import html
import peers
import peer_ui
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qs
import webbrowser

from core import HERE, atomic, config, config_lock, connect, file_lock
from routes import ROUTES, route_of


def revision(cfg):
    return hashlib.sha256(json.dumps(cfg,sort_keys=True).encode()).hexdigest()


def update(root, form):
    if form.get("route") not in ROUTES:
        raise ValueError("请选择一个同步路线")
    vault=form.get("vault","").strip()
    if vault and not Path(vault).expanduser().is_absolute():
        raise ValueError("Obsidian 库需要填写绝对路径")
    fields={k:form.get(k,"").strip() for k in ("cli","space","parent")}
    if any(fields.values()) and not all(fields.values()):
        raise ValueError("飞书配置需要同时填写 CLI、空间 ID 和父节点 token")
    if fields["cli"] and not Path(fields["cli"]).expanduser().is_absolute():
        raise ValueError("飞书 CLI 需要填写本机绝对路径")
    folders=[p.strip() for p in form.get("import_dirs","").splitlines() if p.strip()]
    if any(not Path(p).expanduser().is_absolute() for p in folders):
        raise ValueError("收件箱需要填写绝对路径，每行一个")
    with file_lock(root/"sync.lock",wait=False),config_lock(root):
        _,cfg=config(root)
        if revision(cfg)!=form.get("revision"):
            raise ValueError("配置已在其他窗口更新，请刷新后重新选择")
        if "import_dirs" in form:
            cfg["import_dirs"]=list(dict.fromkeys(folders))
        cfg["vault_explicit"]=True
        cfg.update(route=form["route"],paused=cfg.get("paused",False) if form.get("action")=="preferences" else form.get("paused")=="on",vault=vault or None,
                   feishu=({**(cfg.get("feishu") or {}),**fields} if all(fields.values()) else None))
        if "exchange" in form:
            cfg["exchange"]=form["exchange"].strip()
            cfg["device"]=form.get("device","").strip()
        if cfg.get("exchange"):
            if not cfg.get("device") or len(cfg["device"])>40:
                raise ValueError("请填写设备名称，最多 40 个字符")
            if cfg["route"]=="feishu":
                raise ValueError("多设备同步需要本地笔记，请选择包含 Obsidian 的路线或清空交换目录")
            peers.paths(root,cfg)
        atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))


def clock_text(stamp, today):
    if stamp is None:
        return "等待首次执行"
    prefix = {0:"今天", 1:"明天", -1:"昨天"}.get((stamp.date()-today).days, stamp.strftime("%m/%d"))
    return prefix+" "+stamp.strftime("%H:%M")


def render(root, cfg, token, error="", notice="", view="home", native=False, selected=None):
    from kbsync import status
    from install import registered
    from string import Template
    esc=lambda value:html.escape(str(value if value is not None else ""),quote=True)
    db=connect(root)
    try:
        health=status(root,cfg,db)
        devices=health["devices"]
        panel=peer_ui.panel(root,cfg,db,devices,selected) if view=="devices" else ""
        runs=db.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 100").fetchall()
    finally:
        db.close()
    try:
        enabled=registered() and not cfg.get("paused")
    except (OSError,RuntimeError,subprocess.SubprocessError):
        enabled=None
        error=error or "暂时无法读取系统任务，请刷新后重试"
    plan=schedule_of(cfg)
    now=datetime.now()
    today=now.date()
    if enabled:
        last=max(float(health.get("native_last_run",0)),cfg.get("scheduled_at",0))
        next_at=next_run(plan,last,now)
        hint=("预计下次执行  "+clock_text(next_at,today) if next_at else "等待系统首次调度")
    else:
        hint="可以随时手动同步，已归档的消息会保留。" if cfg.get("paused") else "开启后，系统会在登录期间自动归档对话。"
    last_run=(datetime.fromtimestamp(runs[0]["started"]) if runs else
              datetime.fromisoformat(health["last_run"]).astimezone().replace(tzinfo=None) if health["last_run"] else None)
    routes=[]
    for code,(title,desc) in ROUTES.items():
        checked="checked" if code==route_of(cfg) else ""
        routes.append(f'<label class="option"><input type="radio" name="route" value="{code}" {checked}><span><strong>{title}</strong><small>{desc}</small></span></label>')
    cloud=cfg.get("feishu") or {}
    sinks={"obsidian":"Obsidian 主库","local":"本机笔记目录","feishu":"飞书","obsidian_main":"Obsidian 主库"}
    states=[]
    for key,s in health["sinks"].items():
        text=s.get("error") or s.get("state") or "就绪"
        count=f'已送达 {s["delivered"]:,} · 待传 {s["pending"]:,}' if "delivered" in s else ""
        if s.get("waiting_for_feishu"):
            count+=f' · 等待飞书 {s["waiting_for_feishu"]}'
        states.append(f'<li><strong>{sinks.get(key,key)}</strong><span>{esc(count)}</span><span>{esc(text)}</span></li>')
    pending=sum(s.get("pending",0) for s in health["sinks"].values())
    issues=[]
    if health["source_errors"]:
        issues.append(f'{health["source_errors"]} 个来源解析异常')
    if health["offline_import_dirs"]:
        issues.append(f'{len(health["offline_import_dirs"])} 个收件箱离线')
    if any(s.get("error") for s in health["sinks"].values()):
        issues.extend(f"{sinks.get(key,key)} · {s['error']}" for key,s in health["sinks"].items() if s.get("error"))
    if route_of(cfg)!="obsidian" and not cloud:
        issues.append("飞书尚未连接")
    alert=""
    if devices and (devices["conflicts"] or devices["error"] or devices["pending"]):
        alert=f'<button class="banner caution" data-view="devices">多设备同步需检查 · {devices["conflicts"]} 个冲突　查看 →</button>'
    rows=[]
    for r in runs:
        stamp=datetime.fromtimestamp(r["started"])
        tone={"已完成":"ok","失败":"bad"}.get(r["outcome"],"warn")
        duration="&lt; 0.1 秒" if r["duration"]<.1 else f'{r["duration"]:.1f} 秒'
        rows.append(f"""<tr><td>{stamp:%m/%d %H:%M:%S}</td><td>{esc(r['origin'])}</td>
        <td>+{r["added"]:,}</td><td>{r["pending"] if r["pending"] is not None else "—"}</td><td>{duration}</td>
        <td><span class="tag {tone}">{esc(r['outcome'])}</span><small>{esc(r["detail"])}</small></td></tr>""")
    days="".join(f'<label><input type="checkbox" name="day{i}" {"checked" if i in plan.get("days",range(1,8)) else ""}><span>{d}</span></label>'
                 for i,d in enumerate(DAYS,1))
    interval=plan["kind"]=="interval"
    msg=error or notice
    parts=dict(device_panel=panel,device_alert=alert,exchange=esc(cfg.get("exchange")),device=esc(cfg.get("device")),choices="".join(routes),status="".join(states),vault=esc(cfg.get("vault")),cli=esc(cloud.get("cli")),space=esc(cloud.get("space")),
               import_dirs=esc("\n".join(cfg.get("import_dirs",[]))),parent=esc(cloud.get("parent")),csrf=esc(token),revision=revision(cfg),
               mode=esc(ROUTES[route_of(cfg)][0]), view=view if view in ("home","logs","settings","devices") else "home",
               version=esc((HERE/"VERSION").read_text().strip()), native="yes" if native else "no",
               total=f'{sum(health["messages"].values()):,}', pending=f"{pending:,}", last=clock_text(last_run,today) if last_run else "暂无记录",
               plan=esc(describe(plan)), hint=esc(hint), rows="".join(rows), empty="hidden" if rows else "", table="" if rows else "hidden",
               tone="ok" if enabled else "off", state="状态未知" if enabled is None else "运行中" if enabled else "已暂停" if cfg.get("paused") else "未开启",
               toggle="stop" if enabled else "start", disabled="disabled" if enabled is None else "",
               toggle_label="暂停计划" if enabled else "恢复计划" if cfg.get("paused") else "开启计划",
               toggle_icon="pause" if enabled else "play", days=days, at=esc(plan.get("at","09:00")), minutes=esc(plan.get("minutes",5)),
               kind="interval" if interval else "calendar", save_label="保存并更新计划" if enabled else "保存计划",
               plan_note="保存后即更新系统任务。" if enabled else "保存后可在首页开启计划。",
               message=f'<div class="banner {"danger" if error else "good"}" role="alert">{esc(msg)}</div>' if msg else "",
               issues=f'<button class="banner caution" data-view="settings">{esc(" · ".join(issues))}　查看设置 →</button>' if issues else "",
               data_path=esc(root), sources=esc(" · ".join(f"{s} {v:,}" for s,v in health["messages"].items()) or "尚无消息"),
               empty_title="暂无新版执行明细" if last_run else "还没有执行记录",
               empty_detail="下次同步后会显示本次升级以来的执行明细。" if last_run else "先确认同步到哪里，再试试第一次同步。",
               date=f"{now.month} 月 {now.day} 日　星期{DAYS[now.weekday()]}")
    return Template((HERE/"settings.html").read_text(encoding="utf-8")).substitute(parts)


def perform(root, form):
    from install import change_schedule, registered
    from kbsync import run
    action=form.get("action")
    if action=="refresh":
        return ""
    if action in ("learn","archive","folder"):
        target={"learn":HERE/"Agent-Lab.html","archive":root/"归档面板.html","folder":root}[action]
        if not target.exists():
            raise ValueError("首次同步后即可查看归档面板")
        import sys
        if sys.platform=="darwin" and action!="learn":
            subprocess.run(["/usr/bin/open",str(target)],check=True)
        elif not webbrowser.open(target.as_uri()):
            raise ValueError("请从本机打开 "+str(target))
        return ""
    if action in ("save","preferences"):
        update(root,form)
        return "同步设置已保存，下次同步生效。"
    _,cfg=config(root)
    if revision(cfg)!=form.get("revision"):
        raise ValueError("配置已在其他窗口更新，请刷新后重试")
    if action in ("resolve","draft"):
        return peer_ui.handle(root,cfg,form)
    if action=="once":
        db=connect(root)
        try:
            run(root,cfg,db,force=True,manual=True,expected=cfg)
            row=db.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
            return f'手动同步{row["outcome"]}，新增 {row["added"]} 条，待投递 {row["pending"]} 次。'
        finally:
            db.close()
    if action in ("start","stop"):
        change_schedule(root,action=="start",expected=cfg)
        return "已暂停自动同步，待传队列已保留。" if action=="stop" else "计划已启用，关闭窗口后仍会自动执行。"
    if action=="plan":
        plan=parse_schedule(form)
        if registered() and not cfg.get("paused"):
            change_schedule(root,True,plan,expected=cfg)
            return "系统计划已更新。"
        with config_lock(root):
            if config(root)[1]!=cfg:
                raise ValueError("配置已在其他窗口更新，请刷新")
            cfg["schedule"]=plan
            atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
        return "计划已保存，开启后生效。"
    raise ValueError("不支持的操作")


def action_result(root,form):
    try:
        return perform(root,form),""
    except BlockingIOError:
        return "","另一个同步任务正在执行，请稍后重试。"
    except (ValueError,RuntimeError) as exc:
        return "",str(exc)
    except (OSError,subprocess.SubprocessError,sqlite3.Error) as exc:
        return "",f"操作失败（{type(exc).__name__}），请检查文件访问与系统任务权限。"


def native_page():
    """A single message from the signed app's private stdin pipe. No HTTP server."""
    import os, sys
    from install import prepare
    os.umask(0o077)
    form=json.loads(sys.stdin.buffer.read(8*1024*1024+1))
    if not isinstance(form,dict) or not all(isinstance(v,str) for v in form.values()):
        raise ValueError("无效请求")
    root=prepare()
    message,error=action_result(root,form)
    if not error and form.get("action") in ("folder","archive"):
        return
    print(render(root,config(root)[1],secrets.token_urlsafe(32),error,message,form.get("view"),native=True,selected=form.get("name")))


def serve(root, *, open_browser=True, idle_seconds=600):
    token=secrets.token_urlsafe(32)
    access="/"+secrets.token_urlsafe(24)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def respond(self,code,body):
            data=body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy",f"default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'nonce-{token}'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)
        def allowed(self):
            return self.path==access and self.headers.get("Host")==host
        def do_GET(self):
            if not self.allowed():
                return self.respond(404,"Not found")
            self.server.touched=time.monotonic()
            self.respond(200,render(root,config(root)[1],token))
        def do_POST(self):
            if not self.allowed() or self.headers.get("Origin","http://"+host)!="http://"+host:
                return self.respond(403,"Forbidden")
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=8*1024*1024:
                    return self.respond(413,"Invalid form length")
                form={k:v[-1] for k,v in parse_qs(self.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=28).items()}
                if not secrets.compare_digest(form.get("csrf","").encode(),token.encode()):
                    return self.respond(403,"Forbidden")
                self.server.touched=time.monotonic()
                action=form.get("action")
                if action=="close":
                    self.server.finished=True
                    return self.respond(200,'<!doctype html><meta charset="utf-8"><title>KnowledgeSync</title><p>管理窗口已关闭。已开启的系统任务仍会继续执行。</p>')
                notice,error=action_result(root,form)
                if not error and action in ("learn","archive","folder"):
                    self.send_response(204)
                    self.end_headers()
                    return
                self.server.touched=time.monotonic()
                self.respond(400 if error else 200,render(root,config(root)[1],token,error,notice,form.get("view"),selected=form.get("name")))
            except (ValueError,OSError) as exc:
                self.respond(400,render(root,config(root)[1],token,str(exc)))
    class LocalServer(HTTPServer):
        def get_request(self):
            sock,peer=super().get_request()
            sock.settimeout(3.0)
            return sock,peer

    try:
        listener=LocalServer(("127.0.0.1",0),Handler)
    except PermissionError:
        import sys
        if sys.stdin is None:
            raise
        if sys.stdin.isatty():
            print("系统限制本机网页服务。请选择同步路线：")
            choices=list(ROUTES)
            for index,mode in enumerate(choices,1):
                print(index,ROUTES[mode][0])
            choice=input("编号，或回车取消：").strip()
            if choice in [str(k) for k in range(1,len(choices)+1)]:
                with config_lock(root):
                    _,cfg=config(root)
                    cfg["route"]=choices[int(choice)-1]
                    atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
                print("路线已保存")
        else:
            print("当前环境限制本机网页。可用 kbsync.py route 及对应模式切换路线。",file=sys.stderr)
        return
    with listener as server:
        host=f"127.0.0.1:{server.server_port}"
        url="http://"+host+access
        server.timeout=0.5
        server.touched=time.monotonic()
        server.finished=False
        print(url,flush=True)
        if open_browser and webbrowser.open(url) is False:
            raise RuntimeError("无法打开默认浏览器，请检查浏览器设置。")
        while not server.finished and time.monotonic()-server.touched<idle_seconds:
            server.handle_request()


if __name__=="__main__":
    native_page()
