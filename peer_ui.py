"""Conflict review for both the loopback and native managers."""
from html import escape
from difflib import unified_diff
import json

from core import config, config_lock, connect, file_lock
import peers


def handle(root,cfg,form):
    if not cfg.get("exchange") or not all(k in form for k in ("name","token","merged")):
        raise ValueError("请刷新冲突列表")
    with file_lock(root/"sync.lock",wait=False),config_lock(root):
        if config(root)[1]!=cfg:
            raise ValueError("同步设置已变化，请刷新")
        scope=peers.paths(root,cfg)[2]
        db=connect(root)
        try:
            key=(scope,form["name"])
            row=db.execute("SELECT conflict FROM peer_state WHERE scope=? AND name=?",key).fetchone()
            if not row or not row[0] or json.loads(row[0])["token"]!=form["token"]:
                raise ValueError("冲突版本已变化，请重新核对")
            draft=form["merged"].replace("\r\n","\n")
            peers.validate_text(draft)
            with db:
                db.execute("UPDATE peer_state SET draft=? WHERE scope=? AND name=?",(draft,*key))
            if form["action"]=="draft":
                return "已在本机保存合并稿，尚未发布。"
            if not form.get("choice") or form.get("confirmed")!="on":
                raise ValueError("请选择保留的版本并确认发布")
            peers.synchronize(root,cfg,db,form)
            return "已写入本机笔记和交换目录。另一台设备在网盘传送完成后同步即可。"
        finally:
            db.close()


def changes(local,remote):
    if local is None or local==remote:
        return ""
    if len(local)+len(remote)>150000 or local.count("\n")+remote.count("\n")>3000:
        return "<small>长文请在上方对照全文。</small>"
    lines=unified_diff(local.splitlines(),remote.splitlines(),n=2,lineterm="")
    next(lines,None)
    next(lines,None)
    marked=[]
    for line in lines:
        kind={"+":"addition","-":"removal","@":"context"}.get(line[:1],"")
        marked.append(f'<span class="{kind}">{escape(line)}</span>')
    body="\n".join(marked) or "仅换行符有变化"
    return '<details class="diff"><summary>查看行差异 · − 本机 / + 此版</summary><pre>'+body+'</pre></details>'


def panel(root,cfg,db,health,selected):
    if not health:
        return """<section class="panel pad"><h2>在两台电脑之间同步笔记</h2>
        <p>在每台电脑上选择同一个私有网盘文件夹。请分别保留本地笔记库。</p>
        <button class="text" data-view="settings">前往同步设置 →</button></section>"""
    scope=peers.paths(root,cfg)[2]
    summary=f"""<section class="panel pad"><h2>{escape(cfg['device'])} · {health['conflicts']} 个冲突</h2>
    <small class="path">{escape(cfg['exchange'])}</small>
    <p>已跟踪 {health['files']} 个文件 · {health['pending']} 项写入待恢复</p>
    <small>这里只能确认交换目录的读写。网盘是否传送完成，请查看网盘客户端。</small></section>"""
    if health["error"]:
        summary+=f'<div class="banner danger">{escape(health["error"])}</div>'
    if not health["conflicts"]:
        return summary+'<section class="panel pad"><h2>当前没有待处理的冲突</h2><small>点击「立即同步」检查新版本。</small></section>'
    names=[r[0] for r in db.execute("""SELECT name FROM peer_state WHERE scope=?
             AND conflict IS NOT NULL ORDER BY name""",(scope,))]
    if not names:
        return summary
    name=selected if selected in names else names[0]
    row=db.execute("SELECT conflict,draft FROM peer_state WHERE scope=? AND name=?",(scope,name)).fetchone()
    if not row or not row[0]:
        return summary
    item=json.loads(row[0])
    options="".join(f'<option {"selected" if n==name else ""}>{escape(n)}</option>' for n in names)
    cards=[]
    def card(key,title,text):
        cards.append(f"""<div class="variant"><label><input type="radio" name="choice" value="{key}"> 保留{escape(title)}</label>
        <textarea readonly aria-label="{escape(title)}" rows="10" spellcheck="false">
{escape(text)}</textarea><button type="button" class="text" data-copy>将此版填入合并稿 ↓</button>{changes(item["local"],text)}</div>""")
    if item["local"] is not None:
        card("local","本机版本",item["local"])
    for rid,obj in item["remote"].items():
        card(rid,"「"+obj["device"]+"」 "+obj["time"][:16].replace("T"," ")+" · "+rid[:7],obj["text"])
    draft=row[1] if row[1] is not None else item["local"] or ""
    return summary+f"""
    <form id="select-conflict" class="row panel pad"><select name="name" aria-label="冲突文件">{options}</select>
    <button class="secondary">查看</button></form>
    <form id="merge" class="panel pad">
    <h2>{escape(name)}</h2><small>文件有不同版本，已暂停自动覆盖。选择保留一个版本，或把需要的段落复制到下方合并稿。</small>
    <input type="hidden" name="name" value="{escape(name)}"><input type="hidden" name="token" value="{item['token']}">
    <div class="options">{"".join(cards)}</div>
    <label><input type="radio" name="choice" value="edited"> 使用合并稿</label>
    <textarea name="merged" aria-label="合并稿" rows="12" spellcheck="false">
{escape(draft)}</textarea>
    <small>编辑归档时请保留 knowledge-sync 和 ks 标记。暂存稿只保存在这台设备上。</small>
    <label class="path"><input type="checkbox" name="confirmed"> 我已核对所选内容，确认更新本机并发布到交换目录</label>
    <div class="actions"><button class="secondary" type="button" id="save-draft">暂存合并稿</button>
    <button class="primary" id="publish" disabled>确认并发布</button></div></form>"""
