# SPDX-License-Identifier: AGPL-3.0-or-later
"""テスト共通：一時ディレクトリにデモデータを作り、WSGI を直接呼び出す簡易クライアントで操作する"""
import io
import os
import re
import sys
import tempfile
import uuid
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit

import pytest

_TMP = tempfile.mkdtemp(prefix="staffgate-test-")
os.environ["STAFFGATE_DATA"] = _TMP
os.environ["STAFFGATE_DEMO"] = "0"
os.environ["STAFFGATE_CONFIG"] = os.path.join(_TMP, "no-config.py")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from staffgate import app as appmod  # noqa: E402
from staffgate.seed import reset_demo, DEMO_PASSWORD  # noqa: E402


class Response:
    def __init__(self, status, headers, body):
        self.status_line = status
        self.status = int(status.split()[0])
        self.headers = headers
        self.body = body

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def header(self, name):
        for k, v in self.headers:
            if k.lower() == name.lower():
                return v
        return None

    @property
    def location(self):
        loc = self.header("Location") or ""
        p = urlsplit(loc)
        return p.path + ("?" + p.query if p.query else "")


class Client:
    def __init__(self, app, script_name=""):
        self.app = app
        self.cookies = {}
        self.script_name = script_name

    def request(self, method, path, data=None, files=None, headers=None, environ=None):
        p = urlsplit(path)
        body = b""
        ctype = ""
        if files:
            boundary = uuid.uuid4().hex
            parts = []
            for k, v in (data or {}).items():
                for item in (v if isinstance(v, list) else [v]):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{item}\r\n'.encode())
            for k, (fname, content) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode())
            body = b"".join(parts)
            ctype = f"multipart/form-data; boundary={boundary}"
        elif data is not None:
            body = urlencode(data, doseq=True).encode()
            ctype = "application/x-www-form-urlencoded"
        env = {
            "REQUEST_METHOD": method, "SCRIPT_NAME": self.script_name, "PATH_INFO": p.path,
            "QUERY_STRING": p.query, "SERVER_NAME": "localhost", "SERVER_PORT": "80",
            "SERVER_PROTOCOL": "HTTP/1.1", "REMOTE_ADDR": "127.0.0.1", "HTTP_HOST": "localhost",
            "wsgi.version": (1, 0), "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body),
            "wsgi.errors": io.StringIO(), "wsgi.multithread": False, "wsgi.multiprocess": False,
            "wsgi.run_once": False, "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": ctype,
        }
        if self.cookies:
            env["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        for k, v in (headers or {}).items():
            env["HTTP_" + k.upper().replace("-", "_")] = v
        env.update(environ or {})
        captured = {}

        def start_response(status, hdrs, exc_info=None):
            captured["status"] = status
            captured["headers"] = hdrs

        out = b"".join(self.app(env, start_response))
        for k, v in captured["headers"]:
            if k.lower() == "set-cookie":
                c = SimpleCookie()
                c.load(v)
                for name, m in c.items():
                    if m["expires"] and "1970" in m["expires"] or m["max-age"] == "0" or m.value == "":
                        self.cookies.pop(name, None)
                    else:
                        self.cookies[name] = m.value
        return Response(captured["status"], captured["headers"], out)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, data=None, **kw):
        return self.request("POST", path, data=data or {}, **kw)

    def csrf(self, path="/"):
        r = self.get(path)
        m = re.search(r'name="_csrf" value="([0-9a-f]+)"', r.text)
        assert m, f"CSRF token not found on {path}: {r.status}"
        return m.group(1)

    def login(self, login_id, password=DEMO_PASSWORD):
        r = self.post("/login", {"login_id": login_id, "password": password, "next": "/"})
        assert r.status in (302, 303), r.text[:500]
        return r


@pytest.fixture(scope="session")
def app():
    a = appmod.create_app()
    reset_demo(appmod.UPLOADS)
    return a


@pytest.fixture
def client(app):
    return Client(app)


@pytest.fixture
def login_as(app):
    def _f(login_id, **kw):
        c = Client(app, **kw)
        c.login(login_id)
        return c
    return _f
