"""Windows registration uses only built-in Task Scheduler and current-user registry keys."""
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from core import atomic
from schedule import DEFAULT, next_run

HOST = "org.local.knowledge_sync"


def task_xml(sid, interpreter, runtime, root, plan=DEFAULT):
    task = ET.Element("Task",version="1.4",xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task")
    if plan["kind"] == "interval":
        trigger = ET.SubElement(ET.SubElement(task,"Triggers"),"TimeTrigger")
        ET.SubElement(ET.SubElement(trigger,"Repetition"),"Interval").text=f"PT{plan['minutes']}M"
        ET.SubElement(trigger,"StartBoundary").text=datetime.datetime.now().isoformat(timespec="seconds")
    else:
        trigger = ET.SubElement(ET.SubElement(task,"Triggers"),"CalendarTrigger")
        ET.SubElement(trigger,"StartBoundary").text=next_run(plan).isoformat(timespec="seconds")
        weekly = ET.SubElement(trigger,"ScheduleByWeek")
        days = ET.SubElement(weekly,"DaysOfWeek")
        for n, day in enumerate("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),1):
            if n in plan["days"]:
                ET.SubElement(days,day)
        ET.SubElement(weekly,"WeeksInterval").text="1"
    principal=ET.SubElement(ET.SubElement(task,"Principals"),"Principal",id="Owner")
    for key,value in (("UserId",sid),("LogonType","InteractiveToken"),("RunLevel","LeastPrivilege")):
        ET.SubElement(principal,key).text=value
    settings=ET.SubElement(task,"Settings")
    for key,value in (("MultipleInstancesPolicy","IgnoreNew"),("DisallowStartIfOnBatteries","false"),
                      ("StopIfGoingOnBatteries","false"),("StartWhenAvailable","true"),("ExecutionTimeLimit","PT10M")):
        ET.SubElement(settings,key).text=value
    action=ET.SubElement(ET.SubElement(task,"Actions",Context="Owner"),"Exec")
    ET.SubElement(action,"Command").text=str(interpreter)
    ET.SubElement(action,"Arguments").text=subprocess.list2cmdline(["-X","utf8",str(runtime/"kbsync.py"),"--root",str(root),"sync","--native"])
    ET.SubElement(action,"WorkingDirectory").text=str(runtime)
    return ET.tostring(task,encoding="utf-16",xml_declaration=True)


def identity():
    output=subprocess.check_output(["whoami.exe","/user","/fo","csv","/nh"])
    found=re.search(rb"\bS-1-(?:\d+-)+\d+\b",output,re.I)
    if not found:
        raise RuntimeError("无法识别当前 Windows 用户")
    sid=found[0].decode("ascii")
    return sid,"KnowledgeSync-"+sid


def interpreter_for(runtime):
    bundled = runtime/"runtime"/"python.exe"
    return bundled if bundled.is_file() else Path(sys.executable)


def register_task(runtime, root, plan=DEFAULT):
    sid,name=identity()
    interpreter=interpreter_for(runtime).with_name("pythonw.exe")
    if not interpreter.is_file():
        interpreter=interpreter_for(runtime)
    with tempfile.TemporaryDirectory() as tmp:
        xml=Path(tmp)/"worker.xml"
        xml.write_bytes(task_xml(sid,interpreter,runtime,root,plan))
        subprocess.run(["schtasks.exe","/create","/tn",name,"/xml",str(xml),"/f"],check=True)
    subprocess.run(["schtasks.exe","/query","/tn",name],check=True,stdout=subprocess.DEVNULL)


def task_enabled():
    _,name=identity()
    proc=subprocess.run(["schtasks.exe","/query","/tn",name,"/xml"],capture_output=True,timeout=6)
    if proc.returncode:
        return False
    try:
        xml=proc.stdout
        # Redirected schtasks output can be UTF-16 or console-encoded with a UTF-16 declaration.
        if b"\x00" not in xml:
            xml=xml.decode("utf-8", errors="replace")
        node=ET.fromstring(xml).find("./{*}Settings/{*}Enabled")
        return node is None or node.text != "false"
    except ET.ParseError as exc:
        raise RuntimeError("无法读取 Windows 计划任务") from exc


def stop_task():
    _,name=identity()
    present=subprocess.run(["schtasks.exe","/query","/tn",name],capture_output=True)
    if present.returncode==0:
        subprocess.run(["schtasks.exe","/change","/tn",name,"/disable"],check=True)
        subprocess.run(["schtasks.exe","/end","/tn",name],capture_output=True)


def register_browser(support, manifest):
    import winreg
    # Chrome's native messaging sample uses a batch host. The frame is binary on stdin/stdout.
    host=support/"receive.cmd"
    python=str(interpreter_for(support/"app")).replace("%","%%")
    atomic(host, ('@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
                  f'@"{python}" -X utf8 -u "%~dp0app\\native.py"\r\n@exit /b %errorlevel%\r\n'))
    path=support/(HOST+".json")
    atomic(path,json.dumps(dict(manifest,path=str(host)),ensure_ascii=True))
    for browser in (r"Google\Chrome",r"Microsoft\Edge"):
        key=rf"Software\{browser}\NativeMessagingHosts\{HOST}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle,"",0,winreg.REG_SZ,str(path))
