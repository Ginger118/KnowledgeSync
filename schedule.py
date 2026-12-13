"""One OS-owned schedule for the archive queue. All times use the system clock."""
from datetime import datetime, timedelta
import re

DAYS = "一二三四五六日"
DEFAULT = {"kind": "interval", "minutes": 5}


def schedule_of(cfg):
    return cfg.get("schedule") or DEFAULT


def parse_schedule(form):
    kind = form.get("kind")
    if kind == "interval":
        raw = form.get("minutes", "")
        if not re.fullmatch(r"[0-9]{1,4}", raw) or not 1 <= int(raw) <= 1440:
            raise ValueError("请输入 1 至 1440 之间的整数分钟数")
        return {"kind": kind, "minutes": int(raw)}
    at = form.get("at", "")
    if kind != "calendar" or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at, re.ASCII):
        raise ValueError("请选择有效的执行时间")
    days = [n for n in range(1, 8) if form.get(f"day{n}") == "on"]
    if not days:
        raise ValueError("请至少选择一周中的一天")
    return {"kind": kind, "at": at, "days": days}


def describe(plan):
    if plan["kind"] == "interval":
        n = plan["minutes"]
        return f"每 {n // 60} 小时" if n % 60 == 0 else f"每 {n} 分钟"
    days = plan["days"]
    label = ("每天" if len(days) == 7 else "周一至周五" if days == [1, 2, 3, 4, 5]
             else "每周" + "、".join(DAYS[i-1] for i in days))
    return label + " " + plan["at"]


def next_run(plan, last=0, clock=None):
    """Estimate only. launchd can defer a run or coalesce missed triggers."""
    clock = clock or datetime.now()
    if plan["kind"] == "interval":
        if not last:
            return None
        seconds = plan["minutes"] * 60
        cycles = max(1, int((clock.timestamp() - last) // seconds) + 1)
        return datetime.fromtimestamp(last + cycles * seconds)
    h, m = map(int, plan["at"].split(":"))
    for offset in range(8):
        candidate = (clock + timedelta(days=offset)).replace(hour=h, minute=m, second=0, microsecond=0)
        if candidate.isoweekday() in plan["days"] and candidate > clock:
            return candidate


def mac_trigger(plan):
    if plan["kind"] == "interval":
        return {"StartInterval": plan["minutes"] * 60, "RunAtLoad": True}
    h, m = map(int, plan["at"].split(":"))
    return {"StartCalendarInterval": [{"Weekday": d % 7, "Hour": h, "Minute": m} for d in plan["days"]]}
