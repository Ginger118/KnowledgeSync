"""Dispatch selected material through Agent Cast, then archive verified answers."""
import argparse
import concurrent.futures
import contextlib
from filelock import file_lock
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

import creative

from core import CAST_MARKER, HERE, atomic, now, store

CAST = HERE / "vendor/agent_cast/cast.py"
SCENES = ("plan", "check", "work", "review", "ask") + creative.SCENES


def engine(root, args, workspace=None):
    env = dict(os.environ)
    env.setdefault("AGENT_CAST_CONFIG", str(root / "agent-cast/config.json"))
    if workspace is not None:
        # A task workspace may sit beneath a Git checkout. Never collect the parent diff.
        env["GIT_CEILING_DIRECTORIES"] = str(workspace.parent)
    return subprocess.run([sys.executable, str(CAST), *args], env=env, cwd=workspace,
                          text=True, capture_output=True, encoding="utf-8", errors="replace")


def check_engine(proc):
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout or "Agent Cast 调用失败").strip()[-2400:])


def setup(root, refresh=False):
    cfg = Path(os.environ.get("AGENT_CAST_CONFIG") or root / "agent-cast/config.json")
    if refresh or not cfg.exists():
        check_engine(engine(root, ["setup"]))


def directory(root, job_id):
    if not re.fullmatch("[a-f0-9]{12}", job_id):
        raise ValueError("协作编号无效")
    return root / "cast-jobs" / job_id


def save(folder, job):
    atomic(folder / "job.json", json.dumps(job, ensure_ascii=False, indent=2))


@contextlib.contextmanager
def exclusive(folder):
    try:
        with file_lock(folder / "job.lock", wait=False):
            yield
    except BlockingIOError as exc:
        raise ValueError("该协作仍在执行") from exc


def load_job(folder):
    try:
        return json.loads((folder / "job.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("找不到协作记录") from exc


def inputs(db, seqs, files):
    records = []
    for seq in dict.fromkeys(seqs):
        row = db.execute("SELECT source,title,role,body FROM entries WHERE seq=?", (seq,)).fetchone()
        if row is None:
            raise ValueError(f"找不到第 {seq} 条归档")
        records.append((f"归档 {seq} · {row['source']} · {row['role']} · {row['title']}", row["body"]))
    names = set()
    attachments = []
    for path in files:
        if not path.is_file() or path.name in names:
            raise ValueError(f"附件不存在或文件名重复：{path.name}")
        names.add(path.name)
        attachments.append((path.name, path.read_text(encoding="utf-8")))
    return records, attachments


def create(root, scene, question, member, model, me, materials, batch):
    folder = directory(root, uuid.uuid4().hex[:12])
    workspace = folder / "workspace"
    workspace.mkdir(parents=True, mode=0o700)
    records, files = materials
    for name, content in files:
        atomic(workspace / name, content)
    sections = [question]
    for label, body in [*records, *files]:
        sections.append(f"参考资料 · {label}\n{body}")
    atomic(folder / "original.txt", "\n\n".join(sections))
    job = {"id":folder.name, "batch":batch, "scene":scene, "task":question,
           "member":member, "model":model, "me":me, "created":now(), "status":"ready",
           "materials":[label for label, _ in [*records,*files]], "rounds":[]}
    save(folder,job)
    return folder


def unpack_output(proc, explicit):
    check_engine(proc)
    body, sep, footer = proc.stdout.rstrip().rpartition("\n\n[接下来] ")
    if not sep or not body.strip():
        raise ValueError("Agent Cast 没有返回完整答复")
    match = re.search(r"\n\[会话 ID：([^:\]\n]+):([^\]\n]+)\]$", footer)
    called = re.search(r"^\[cast\] 已交给 ([^（\n]+)（", proc.stderr, re.M)
    member = match[1] if match else (called[1] if called else explicit)
    if not member or (explicit and explicit != member):
        raise ValueError("无法核对实际答复的成员")
    return {"member":member, "session":match[2] if match else None, "text":body.strip()}


def execute(root, folder, followup=None):
    with exclusive(folder):
        job = load_job(folder)
        previous = job["rounds"]
        if job.get("desktop"):
            raise ValueError("桌面任务请使用 cast collect 交回结果")
        if job["status"]=="accepted":
            raise ValueError("该答复已经采用")
        if job["scene"]=="review" and len(previous)>=2:
            raise ValueError("审改动最多两轮")
        if previous and not followup:
            raise ValueError("请写明本轮追问或复核要求")
        if not previous and followup and job["status"]!="ready":
            raise ValueError("首次执行未完成，请用 retry 重试原任务")
        original = (folder / "original.txt").read_text(encoding="utf-8")
        visual = job["scene"] in creative.SCENES
        current = followup or (creative.prepare(folder,job) if visual else original)
        if visual and followup:
            current += "\n\n" + creative.BRIEFS[job["scene"]]
        member = previous[-1]["member"] if previous else job["member"]
        session = previous[-1]["session"] if previous else None
        if previous and not session:
            current = f"原始任务及材料\n{original}\n\n上一轮答复\n{previous[-1]['text']}\n\n追问\n{current}"
        task_file = folder / "current.txt"
        atomic(task_file, f"{CAST_MARKER}{job['id']}]\n{current}")
        workspace = folder / "workspace"
        args = ["run", "work" if visual else job["scene"], str(workspace), str(task_file)]
        for flag, val in [("--to",member),("--me",job["me"]),("--model",job["model"])]:
            if val:
                args.extend([flag,val])
        if session:
            args.extend(["--resume",f"{member}:{session}"])
        job.update(status="running", last_request=followup, error=None)
        save(folder,job)
        try:
            if visual:
                prior = workspace / creative.OUTPUT[job["scene"]]
                if prior.exists() or prior.is_symlink():
                    saved = folder / "previous-outputs" / uuid.uuid4().hex / prior.name
                    saved.parent.mkdir(parents=True)
                    prior.replace(saved)
            result = unpack_output(engine(root,args,workspace),member)
            if job["scene"]=="image":
                result["text"] += "\n\n"+creative.collect_file(folder,"image")
                job["artifact"]="deliverables/result.png"
            elif job["scene"]=="design":
                creative.collect_file(folder,"design")
                job["artifact"]="deliverables/design.md"
        except BaseException as exc:
            job.update(status="failed",error=str(exc) or type(exc).__name__)
            save(folder,job)
            raise
        result.update(at=now(), request=followup or job["task"])
        atomic(folder / "answer.md", result["text"]+"\n")
        previous.append(result)
        job["status"]="draft"
        save(folder,job)
        return dict(summary(job),answer=result["text"],workspace=str(workspace))


def summary(job):
    last = job["rounds"][-1] if job["rounds"] else {}
    return {"id":job["id"],"batch":job["batch"],"scene":job["scene"],"member":last.get("member") or job["member"],
            "artifact":job.get("artifact"),"status":job["status"],"rounds":len(job["rounds"]),"task":job["task"],"error":job.get("error")}


def list_jobs(root):
    jobs = [load_job(p.parent) for p in (root / "cast-jobs").glob("*/job.json")]
    return [summary(job) for job in sorted(jobs,key=lambda x:x["created"],reverse=True)]


def accept(root, db, folder, edited):
    with exclusive(folder):
        job = load_job(folder)
        if job["status"]=="accepted":
            return summary(job)
        if job["status"]!="draft":
            raise ValueError("只有已完成的草稿可以采用")
        last = job["rounds"][-1]
        content = edited.read_text(encoding="utf-8").strip() if edited else last["text"]
        if not content:
            raise ValueError("采用的正文为空")
        label = f"协作成员：{last['member']} · 场景：{job['scene']} · 第 {len(job['rounds'])} 轮"
        if job.get("artifact"):
            label += f"\n本机协作文件：cast-jobs/{job['id']}/{job['artifact']}"
        if job["materials"]:
            label += "\n来源："+"、".join(job["materials"])
        body = f"{job['task']}\n\n{label}\n\n{content}"
        with db:
            receipt = db.execute("SELECT uid FROM entries WHERE source='协作' AND thread=? AND mid='accepted'",(job["id"],)).fetchone()
            if not receipt:
                store(db,"协作",job["id"],"accepted",now(),"assistant",job["task"].splitlines()[0],body,"")
        job.update(status="accepted",accepted_at=now())
        save(folder,job)
        return summary(job)


def add_commands(sub):
    cast=sub.add_parser("cast", help="多 Agent 协作与知识归档")
    cmds=cast.add_subparsers(dest="action",required=True)
    cmds.add_parser("agents",help="扫描本机成员及场景")
    cfg=cmds.add_parser("configure",help="配置 Agent Cast 成员、模型和场景默认值")
    cfg.add_argument("operation",choices=["set","member","models","show"])
    cfg.add_argument("arguments",nargs=argparse.REMAINDER)
    call=cmds.add_parser("run",help="用同一份原始 brief 分别委派给选定的成员")
    call.add_argument("scene",help="design | image | plan | check | work | review | ask 或自定义场景名")
    call.add_argument("question")
    call.add_argument("--entry",type=int,action="append",default=[])
    call.add_argument("--file",type=Path,action="append",default=[])
    call.add_argument("--to",action="append",default=[])
    call.add_argument("--model")
    call.add_argument("--me")
    call.add_argument("--open",action="store_true",help="打开视觉桌面任务对应的客户端")
    collect=cmds.add_parser("collect",help="交回桌面生成的图片或设计说明")
    collect.add_argument("id")
    collect.add_argument("--file",type=Path)
    cmds.add_parser("list")
    for action in ("show","resume","retry","accept"):
        cmd=cmds.add_parser(action)
        cmd.add_argument("id")
        if action=="resume":
            cmd.add_argument("question")
        if action=="accept":
            cmd.add_argument("--edited",type=Path,help="采用人工核实或合并后的 Markdown 文本")


def command(root, db, args):
    if args.action=="collect":
        folder=directory(root,args.id)
        with exclusive(folder):
            job=load_job(folder)
            if not job.get("desktop") or job["status"]!="handoff":
                raise ValueError("只有等待交付的桌面任务可以收件")
            body=creative.collect_file(folder,job["scene"],args.file)
            job["artifact"]="deliverables/"+creative.OUTPUT[job["scene"]]
            job["rounds"].append(dict(member=job["member"],session=None,text=body,at=now(),request=job["task"]))
            atomic(folder/"answer.md",body+"\n")
            job.update(status="draft",error=None)
            save(folder,job)
            return summary(job)
    if args.action=="agents":
        check_engine(engine(root,["setup"]))
        path=Path(os.environ.get("AGENT_CAST_CONFIG") or root/"agent-cast/config.json")
        manifest=json.loads(path.read_text(encoding="utf-8"))
        return {"members":{k:v.get("label",k) for k,v in manifest["members"].items()},
                "built_in_scenes":list(SCENES)}
    if args.action=="configure":
        p=engine(root,[args.operation,*args.arguments])
        check_engine(p)
        return p.stdout.strip()
    if args.action=="list":
        return list_jobs(root)
    if args.action=="run":
        if not re.fullmatch("[a-z][a-z0-9-]*",args.scene) or not args.question.strip():
            raise ValueError("需要有效的场景和任务")
        visual=args.scene in creative.SCENES
        if getattr(args,"open",False) and not visual:
            raise ValueError("--open 仅用于桌面视觉任务")
        desktop="gemini-desktop" if args.scene=="image" else "antigravity-desktop"
        targets=list(dict.fromkeys(args.to))
        if visual:
            if not targets:
                targets=["antigravity" if args.scene=="design" and creative.has_agy(root) and args.me!="antigravity" and not getattr(args,"open",False) else desktop]
            if len(targets)!=1 or targets[0] not in {"antigravity",desktop}:
                raise ValueError(f"此场景可选 antigravity 或 {desktop}")
            if targets==[desktop] and args.model:
                raise ValueError("请在桌面客户端中选择模型")
            if getattr(args,"open",False) and targets!=[desktop]:
                raise ValueError(f"打开桌面请指定 --to {desktop}")
            if any(p.name.casefold()==creative.OUTPUT[args.scene] for p in args.file):
                raise ValueError("附件与预留的交付文件同名")
        targets=targets or [None]
        if args.model and (len(targets)!=1 or not targets[0]):
            raise ValueError("指定模型时请选择一个明确的成员")
        if not visual or targets!=[desktop]:
            setup(root, refresh=visual)
        materials=inputs(db,args.entry,args.file)
        batch=uuid.uuid4().hex[:12]
        folders=[create(root,args.scene,args.question,t,args.model,args.me,materials,batch) for t in targets]
        if visual and targets==[desktop]:
            folder=folders[0]
            job=load_job(folder)
            creative.prepare(folder,job)
            job.update(desktop=True,status="handoff")
            save(folder,job)
            opened=creative.open_client(args.scene) if getattr(args,"open",False) else None
            return [dict(summary(job),brief=str(folder/"brief.md"),workspace=str(folder/"workspace"),
                         expected_file=creative.OUTPUT[args.scene],opened=opened)]
        def perform(folder):
            try:
                return execute(root,folder)
            except (OSError, ValueError) as exc:
                result=summary(load_job(folder))
                result["error"]=str(exc)
                return result
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(targets),4)) as pool:
            return list(pool.map(perform,folders))
    folder=directory(root,args.id)
    if args.action=="show":
        return dict(load_job(folder),workspace=str(folder/"workspace"))
    if args.action=="accept":
        return accept(root,db,folder,args.edited)
    if args.action=="retry":
        job=load_job(folder)
        if job["status"] not in {"running","failed","ready"}:
            raise ValueError("只有未完成的任务可重试")
        return execute(root,folder,job.get("last_request"))
    return execute(root,folder,args.question)
