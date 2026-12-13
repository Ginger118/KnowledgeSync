import http.client
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode,urlsplit

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from core import atomic,config,connect
from settings_ui import revision,serve


class SettingsHTTPTests(unittest.TestCase):
    def test_real_handler_requests_without_network(self):
        class Request:
            def __init__(self,raw):
                self.request=io.BytesIO(raw)
                self.out=bytearray()
            def makefile(self,mode,size):
                return self.request
            def sendall(self,data):
                self.out.extend(data)
        class Server:
            def __init__(self,addr,handler):
                self.handler=handler
                self.server_port=12345
            def __enter__(self):
                return self
            def __exit__(self,*_):
                pass
            def handle_request(self):
                path=urlsplit(urls[-1]).path
                def call(method,host,fields):
                    form=urlencode(fields).encode()
                    req=Request(f"{method} {path} HTTP/1.0\r\nHost: {host}\r\nContent-Length: {len(form)}\r\n\r\n".encode()+form)
                    self.handler(req,("127.0.0.1",12345),self)
                    return bytes(req.out).decode()
                host="127.0.0.1:12345"
                assert "403 Forbidden" in call("POST","elsewhere",{})
                assert "403 Forbidden" in call("POST",host,{"csrf":"bad"})
                page=call("GET",host,{})
                token=re.search('name="csrf" value="([^"]+)"',page)[1]
                assert "200 OK" in page
                before=(root/"config.json").read_bytes()
                with patch("settings_ui.webbrowser.open",return_value=True) as opened:
                    assert "204 No Content" in call("POST",host,{"csrf":token,"action":"learn"})
                    opened.assert_called_once_with((APP/"Agent-Lab.html").as_uri())
                assert (root/"config.json").read_bytes()==before and not self.finished
                plan={"csrf":token,"revision":revision(cfg),"action":"plan","kind":"interval","minutes":"15"}
                with patch("install.registered",return_value=False):
                    res=call("POST",host,plan)
                    assert "每 15 分钟" in res and not self.finished
                    assert "400 Bad Request" in call("POST",host,plan)
                    res=call("POST",host,{"csrf":token,"revision":revision(config(root)[1]),"route":"feishu","action":"preferences","view":"settings"})
                    assert 'data-page="settings"' in res and not self.finished
                    res=call("POST",host,{"csrf":token,"action":"close"})
                assert "200 OK" in res
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cfg={"start_day":"2026-12-10","vault":None,"feishu":None}
            atomic(root/"config.json",json.dumps(cfg))
            connect(root).close()
            urls=[]
            with patch("settings_ui.HTTPServer", Server), patch("settings_ui.webbrowser.open",side_effect=urls.append), patch("builtins.print"):
                serve(root)
            self.assertEqual(config(root)[1]["route"],"feishu")
