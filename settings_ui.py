"""A short-lived, loopback-only preferences window. No background web server."""
import hashlib
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qs
import webbrowser

from core import HERE, atomic, config, config_lock, connect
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
    with config_lock(root):
        _,cfg=config(root)
        if revision(cfg)!=form.get("revision"):
            raise ValueError("配置已在其他窗口更新，请刷新后重新选择")
        if "import_dirs" in form:
            cfg["import_dirs"]=list(dict.fromkeys(folders))
        cfg["vault_explicit"]=True
        cfg.update(route=form["route"],paused=form.get("paused")=="on",vault=vault or None,
                   feishu=({**(cfg.get("feishu") or {}),**fields} if all(fields.values()) else None))
        atomic(root/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))


def render(root, cfg, token, error=""):
    esc=lambda value:html.escape(str(value or ""),quote=True)
    from kbsync import status
    db=connect(root)
    try:
        health=status(root,cfg,db)
    finally:
        db.close()
    routes=[]
    for code,(title,desc) in ROUTES.items():
        checked="checked" if code==route_of(cfg) else ""
        routes.append(f'<label class="option"><input type="radio" name="route" value="{code}" {checked}><span><strong>{title}</strong><small>{desc}</small></span></label>')
    cloud=cfg.get("feishu") or {}
    sinks={"obsidian":"Obsidian 主库","local":"本机笔记目录","feishu":"飞书","obsidian_main":"Obsidian 主库"}
    states=[]
    for key,s in health["sinks"].items():
        text=s.get("error") or s.get("state") or "就绪"
        count=f'已送达 {s["delivered"]} · 待传 {s["pending"]}' if "delivered" in s else ""
        if s.get("waiting_for_feishu"):
            count+=f' · 等待飞书 {s["waiting_for_feishu"]}'
        states.append(f'<li><strong>{sinks.get(key,key)}</strong><small>{esc(count)}</small><span>{esc(text)}</span></li>')
    parts=dict(choices="".join(routes),status="".join(states),vault=esc(cfg.get("vault")),cli=esc(cloud.get("cli")),space=esc(cloud.get("space")),
               import_dirs=esc("\n".join(cfg.get("import_dirs",[]))),parent=esc(cloud.get("parent")),csrf=esc(token),revision=revision(cfg),paused="checked" if cfg.get("paused") else "",
               error='<p role="alert">'+esc(error)+'</p>' if error else "",mode=esc(ROUTES[route_of(cfg)][0]))
    from string import Template
    return Template((HERE/"settings.html").read_text(encoding="utf-8")).substitute(parts)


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
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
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
                if not 0<n<=16384:
                    return self.respond(413,"Invalid form length")
                form={k:v[-1] for k,v in parse_qs(self.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=20).items()}
                if not secrets.compare_digest(form.get("csrf",""),token):
                    return self.respond(403,"Forbidden")
                if form.get("action")=="learn":
                    opened=webbrowser.open((HERE/"Agent-Lab.html").as_uri())
                    if opened:
                        self.send_response(204)
                        self.end_headers()
                        return
                    return self.respond(200,'<meta charset="utf-8"><p>请在软件目录双击 Agent-Lab.html 打开课程。可使用浏览器返回键回到设置。</p>')
                if form.get("action")!="close":
                    update(root,form)
                    message="设置已保存，下次同步生效。"
                else:
                    message="设置窗口已关闭。"
                self.server.finished=True
                self.respond(200,'<!doctype html><meta charset="utf-8"><title>KnowledgeSync</title><p>'+message+'现在可以关闭这个标签页。</p>')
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
        if open_browser:
            webbrowser.open(url)
        while not server.finished and time.monotonic()-server.touched<idle_seconds:
            server.handle_request()
