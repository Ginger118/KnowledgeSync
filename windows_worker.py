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

HOST = "org.local.knowledge_sync"


def task_xml(sid, interpreter, runtime, root):
    task = ET.Element("Task",version="1.4",xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task")
    trigger = ET.SubElement(ET.SubElement(task,"Triggers"),"TimeTrigger")
    ET.SubElement(ET.SubElement(trigger,"Repetition"),"Interval").text="PT5M"
    ET.SubElement(trigger,"StartBoundary").text=datetime.datetime.now().isoformat(timespec="seconds")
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


def register_task(runtime, root):
    sid,name=identity()
    interpreter=Path(sys.executable).with_name("pythonw.exe")
    if not interpreter.is_file():
        interpreter=Path(sys.executable)
    with tempfile.TemporaryDirectory() as tmp:
        xml=Path(tmp)/"worker.xml"
        xml.write_bytes(task_xml(sid,interpreter,runtime,root))
        subprocess.run(["schtasks.exe","/create","/tn",name,"/xml",str(xml),"/f"],check=True)
    subprocess.run(["schtasks.exe","/query","/tn",name],check=True,stdout=subprocess.DEVNULL)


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
    python=str(sys.executable).replace("%","%%")
    atomic(host, ('@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
                  f'@"{python}" -X utf8 -u "%~dp0app\\native.py"\r\n@exit /b %errorlevel%\r\n'))
    path=support/(HOST+".json")
    atomic(path,json.dumps(dict(manifest,path=str(host)),ensure_ascii=True))
    for browser in (r"Google\Chrome",r"Microsoft\Edge"):
        key=rf"Software\{browser}\NativeMessagingHosts\{HOST}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,key,0,winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle,"",0,winreg.REG_SZ,str(path))
