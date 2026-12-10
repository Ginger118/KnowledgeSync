import json
import re
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from core import atomic, digest

LABELS = {"user":"我", "assistant":"助手"}


def group_key(row):
    return (row["source"], row["thread"], row["at"][:10])


def identity(group):
    return digest(json.dumps(group,ensure_ascii=False))[:16]


def obsidian(root, vault, group, rows):
    if not vault.is_dir():
        raise RuntimeError("Obsidian 库离线或路径无效")
    source, _, day = group
    key = identity(group)
    directory = vault / "归档笔记" / "AI 对话" / day[:7] / source
    path = directory / f"{day} {key}.md"
    owner = f"<!-- knowledge-sync:{key} -->"
    exists = path.exists()
    old = path.read_text(encoding="utf-8") if exists else ""
    if exists and owner not in old.splitlines()[:8]:
        raise RuntimeError("同名文件归属不明，保留现有笔记")
    if exists:
        text = old
    else:
        title = " ".join(rows[0]["title"].split())[:100]
        text = f"{owner}\n# {title}\n\n{source} · {day}\n"
    markers = set(re.findall(r"^<!-- ks:([a-f0-9]{64}) -->$",text,re.M))
    for row in rows:
        if row["uid"] not in markers:
            # Quote transcript content so it cannot inject archive markers or active vault embeds.
            quoted = "\n".join("> " + s for s in row["body"].splitlines())
            text += f'\n<!-- ks:{row["uid"]} -->\n## {row["at"][11:16]} · {LABELS[row["role"]]}\n\n{quoted}\n'
    if text != old:
        if exists:
            backup = root/"backups"/key/(digest(old)+".md")
            if not backup.exists():
                atomic(backup,old)
        if exists and path.read_text(encoding="utf-8")!=old:
            raise RuntimeError("笔记正在编辑，将在下轮重新合并")
        atomic(path,text)
    return path


def block_header(row, index):
    return f'{LABELS[row["role"]]} · {row["at"][11:16]} · {row["uid"][:20]}/{index+1}'


class Feishu:
    def __init__(self, cfg):
        self.cli = cfg["cli"]
        self.parent = cfg["parent"]
        self.space = str(cfg["space"])
        if not self.parent or not self.space:
            raise ValueError("飞书缺少归档位置")
        self.scope = "feishu:" + digest(self.space+"/"+self.parent)[:20]

    def api(self, method, path, query=None, body=None):
        args = [self.cli,"api",method,"/open-apis/"+path,"--as","user","--format","json"]
        if query:
            args += ["--params",json.dumps(query,ensure_ascii=False)]
        if body is not None:
            args += ["--data","-"]
        r = subprocess.run(args,input=json.dumps(body,ensure_ascii=False) if body is not None else None,
                           capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=50)
        try:
            raw = json.loads(r.stdout.strip())
        except ValueError:
            raw = {}
        if r.returncode or not raw or raw.get("ok") is False or raw.get("code",0):
            msg = (r.stderr+r.stdout).lower()
            if any(s in msg for s in ("keychain","storage is not writable","operation not permitted")):
                raise RuntimeError("系统限制飞书凭据存取，请在本机终端运行接入")
            if any(s in msg for s in ("expired","auth login","unauthorized","authentication","9999166")):
                raise RuntimeError("飞书授权需要续期")
            if any(s in msg for s in ("permission","forbidden","99991672","403")):
                raise RuntimeError("飞书目标或 API 权限不足")
            if any(s in msg for s in ("429","rate limit","frequency")):
                raise RuntimeError("飞书限流，等待重试")
            raise RuntimeError("飞书调用失败，网络或服务未就绪")
        data = raw.get("data",raw)
        if "code" in data and data["code"] != 0:
            raise RuntimeError("飞书服务返回非零状态")
        return data.get("data",data)

    def pages(self, path, query):
        token = None
        seen = set()
        while True:
            params = dict(query)
            if token:
                params["page_token"] = token
            data = self.api("GET",path,params)
            if not isinstance(data.get("items"),list):
                if data.get("has_more") is False and not data.get("items"):
                    return
                raise RuntimeError("飞书分页响应格式不符")
            yield from data["items"]
            if not data.get("has_more"):
                return
            token = data.get("page_token")
            if not token or token in seen:
                raise RuntimeError("飞书分页不完整")
            seen.add(token)

    def document(self, db, group, title):
        key = self.scope+"/"+identity(group)
        old = db.execute("SELECT doc FROM remote WHERE k=?",(key,)).fetchone()
        if old:
            return old[0]
        source, _, day = group
        tag = "〔"+identity(group)+"〕"
        path = "wiki/v2/spaces/"+quote(self.space,safe="")+"/nodes"
        children = self.pages(path,{"parent_node_token":self.parent,"page_size":50})
        found = [x for x in children if x.get("title","").endswith(tag) and x.get("obj_type")=="docx"]
        if len(found)>1:
            raise RuntimeError("飞书同一会话出现多个候选文档，需要核对")
        if found:
            node = found[0]
        else:
            name = f'{day} · {source} · {" ".join(title.split())[:36]} {tag}'
            node = self.api("POST",path,body={"title":name,"obj_type":"docx","node_type":"origin",
                                              "parent_node_token":self.parent})["node"]
        with db:
            db.execute("INSERT OR REPLACE INTO remote VALUES(?,?,?)",(key,node["obj_token"],node["node_token"]))
        return node["obj_token"]

    def block_texts(self, doc):
        token = quote(doc,safe="")
        path = f"docx/v1/documents/{token}/blocks/{token}/children"
        for block in self.pages(path,{"page_size":100}):
            yield "".join(e.get("text_run",{}).get("content","") for e in block.get("text",{}).get("elements",[]))

    def mirror(self, db, group, rows):
        remote = db.execute("SELECT doc FROM remote WHERE k=?", (self.scope+"/"+identity(group),)).fetchone()
        if not remote:
            raise RuntimeError("找不到飞书文档回执")
        blocks = {}
        for value in self.block_texts(remote[0]):
            header, separator, body = value.partition("\n")
            if separator:
                blocks[header] = body if header not in blocks else None
        result = []
        for row in rows:
            parts = []
            for start in range(0,len(row["body"]),1100):
                header = block_header(row,start//1100)
                if blocks.get(header) is None:
                    raise RuntimeError("飞书原文的同步标记缺失或重复，保留待传记录")
                parts.append(blocks[header])
            result.append(dict(row,body="".join(parts)))
        return result

    def push(self, db, group, rows):
        doc = quote(self.document(db,group,rows[0]["title"]),safe="")
        path = f"docx/v1/documents/{doc}/blocks/{doc}/children"
        existing = set(self.block_texts(doc))
        wanted = []
        for row in rows:
            body = row["body"]
            for idx, start in enumerate(range(0,len(body),1100)):
                header = block_header(row,idx)
                wanted.append(header+"\n"+body[start:start+1100])
        missing = [s for s in wanted if s not in existing]
        for start in range(0,len(missing),12):
            batch = missing[start:start+12]
            # A deterministic RFC 4122 version-4 shaped token binds the exact request body.
            token = str(uuid.UUID(bytes=bytes.fromhex(digest(doc+json.dumps(batch)))[:16],version=4))
            children = [{"block_type":2,"text":{"elements":[{"text_run":{"content":s}}]}} for s in batch]
            self.api("POST",path,{"client_token":token},{"children":children,"index":-1})
            time.sleep(0.4)
        if missing and not set(wanted).issubset(self.block_texts(doc)):
            raise RuntimeError("飞书正文回读未完整，保留队列")
