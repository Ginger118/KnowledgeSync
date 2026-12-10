import html
from pathlib import Path
from urllib.parse import quote

from collaborate import list_jobs
from core import HERE, atomic, now
from sinks import group_key, identity
from routes import ROUTES

def dashboard(root, db, state):
    esc=lambda s: html.escape(str(s),quote=True)
    names={"local":"本机 Markdown","obsidian":"Obsidian 主库","obsidian_main":"Obsidian 主库","feishu":"飞书知识库"}
    cards=[]
    for dest, info in state["sinks"].items():
        status=info.get("error") or info.get("state") or "已就绪"
        detail=f'已送达 {info["delivered"]} 条 · 等待 {info["pending"]} 条' if "delivered" in info else ""
        if info.get("waiting_for_feishu"):
            detail+=f' · 等待飞书 {info["waiting_for_feishu"]} 条'
        cards.append(f'<section><h2>{esc(names.get(dest,dest))}</h2><b>{detail}</b><p>{esc(status)}</p></section>')
    rows=db.execute("""SELECT * FROM entries e WHERE seq=(SELECT MIN(seq) FROM entries p WHERE
        p.source=e.source AND p.thread=e.thread AND substr(p.at,1,10)=substr(e.at,1,10))
        ORDER BY at DESC LIMIT 100""")
    notes=[]
    for row in rows if state.get("notes_directory") else ():
        source,thread,day=group_key(row)
        file=Path(state["notes_directory"])/"归档笔记"/"AI 对话"/day[:7]/source/(day+" "+identity((source,thread,day))+".md")
        if file.exists():
            href=quote(file.relative_to(root).as_posix()) if file.is_relative_to(root) else file.as_uri()
            notes.append(f'<li><a href="{esc(href)}">{esc(row["title"])}</a><small>{esc(source)} · {esc(day)}</small></li>')
    states={"handoff":"等待桌面交付","ready":"待执行","running":"执行中","draft":"待核实","accepted":"已采用","failed":"失败"}
    activity=[]
    for job in list_jobs(root)[:20]:
        title=esc(job["task"][:100])
        if job["rounds"]:
            title=f'<a href="cast-jobs/{esc(job["id"])}/answer.md">{title}</a>'
        if job["status"]=="handoff":
            title=f'<a href="cast-jobs/{esc(job["id"])}/brief.md">{title}</a>'
        if job.get("artifact"):
            title+=f' · <a href="cast-jobs/{esc(job["id"])}/{esc(job["artifact"])}">查看交付文件</a>'
        activity.append(f'<li>{title}<small>{esc(job["member"] or "按场景选择")} · {esc(states.get(job["status"],job["status"]))} · {esc(job["id"])}</small></li>')
    collaboration="<h2>协作记录</h2><ul>"+"".join(activity)+"</ul>" if activity else ""
    atomic(root/"归档面板.html",f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AI 对话归档</title>
<style>*{{box-sizing:border-box}}body{{font:16px/1.65 Inter,-apple-system,BlinkMacSystemFont,sans-serif;background:#f5f5f1;color:#202922;margin:0}}
main{{max-width:960px;margin:7vh auto;padding:0 24px}}h1{{font-size:clamp(32px,6vw,57px);line-height:1.05;letter-spacing:-.06em;margin:0 0 .45em}}
h2{{font-size:1.03rem;margin:0 0 .5rem}}p,small{{color:#526155}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:28px 0 40px}}
section{{padding:18px;background:white;border:1px solid #d0d8cf;border-radius:12px}}section p{{margin:.5em 0 0;font-size:.9rem}}
ul{{padding:0;list-style:none}}li{{border-top:1px solid #d0d8cf;padding:12px 0;display:grid;gap:3px}}a{{color:#235841;text-decoration-thickness:1px;text-underline-offset:3px}}</style>
<main><h1>AI 对话归档</h1><p><a href="{esc((HERE/'Agent-Lab.html').as_uri())}">打开 Agent 工作课</a></p><p>{ROUTES[state["route"]][0]} · {"已暂停" if state.get("paused") else "同步已启用"}</p><p>更新于 {esc((state['last_run'] or now())[:19].replace('T',' '))}（北京时间） · 来源解析错误 {state['source_errors']} 个 · 离线收件箱 {len(state.get('offline_import_dirs',[]))} 个</p>
<div class="grid">{''.join(cards)}</div>{collaboration}<h2>最近归档</h2><ul>{''.join(notes) or '<li>等待首条对话</li>'}</ul></main></html>""")
