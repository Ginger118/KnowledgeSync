"""Choose destinations without changing the stable delivery receipt keys."""
from dataclasses import dataclass
from pathlib import Path

from core import digest
from sinks import Feishu, obsidian

ROUTES = {
    "obsidian": ("直连 Obsidian","直接写入所选笔记库"),
    "feishu": ("只同步到飞书","归档到私人飞书知识库"),
    "relay": ("飞书 → Obsidian","飞书确认后，从云文档读取正文写入笔记库"),
    "parallel": ("飞书 + Obsidian","两端分别投递，各自重试"),
}


def route_of(cfg):
    mode = cfg.get("route","parallel")
    if mode not in ROUTES:
        raise ValueError("未知同步路线："+str(mode))
    return mode


@dataclass
class Mirror:
    target: object
    write: object

    @property
    def requires(self):
        return self.target.scope if self.target else "feishu:unconfigured"

    def __call__(self, db, group, rows):
        self.write(db,group,self.target.mirror(db,group,rows))


def sinks_for(root,cfg):
    mode=route_of(cfg)
    target=Feishu(cfg["feishu"]) if cfg.get("feishu") and mode!="obsidian" else None
    vault=Path(cfg["vault"]).expanduser().resolve() if cfg.get("vault") else root/"Obsidian"
    key="obsidian:"+digest(str(vault))[:20] if cfg.get("vault") else "local"
    def write(db,group,rows):
        return obsidian(root,vault,group,rows)
    cloud={target.scope:target.push} if target else {}
    if mode=="feishu":
        return cloud
    if mode=="relay":
        return {**cloud,key:Mirror(target,write)}
    if mode=="obsidian":
        return {key:write}
    # Pre-route versions maintained an independent local Markdown archive.
    local={"local": lambda db,g,r:obsidian(root,root/"Obsidian",g,r)} if key!="local" else {}
    return {**local,key:write,**cloud}
