# SPDX-License-Identifier: AGPL-3.0-or-later
"""セキュリティまわりの回帰テスト"""
import pytest

from staffgate import auth, csvio
from staffgate.app import safe_path
from staffgate.models import AccountRecord, Task, User


def test_login_required_redirects(client):
    r = client.get("/cases")
    assert r.status in (302, 303)
    assert r.location.startswith("/login?next=/cases")


def test_login_wrong_password(client):
    r = client.post("/login", {"login_id": "admin", "password": "wrong-password"})
    assert r.status == 200
    assert "ログインIDまたはパスワードが違います" in r.text
    assert "sg_session" not in client.cookies


def test_unknown_user_same_message(client):
    r = client.post("/login", {"login_id": "no-such-user", "password": "x"})
    assert "ログインIDまたはパスワードが違います" in r.text


@pytest.mark.parametrize("url", ["//evil.example", "/\\evil.example", "https://evil.example", "/ok\r\nX: y", ""])
def test_safe_path_rejects_offsite(url):
    assert safe_path(url) == "/"


def test_safe_path_allows_local():
    assert safe_path("/cases/1?x=1") == "/cases/1?x=1"


def test_login_open_redirect_blocked(client):
    r = client.post("/login", {"login_id": "hr", "password": "demo-pass", "next": "/\\evil.example"})
    assert r.status in (302, 303)
    assert r.location == "/"


def test_csrf_required(login_as):
    c = login_as("hr")
    r = c.post("/cases/1/action", {"act": "note", "note": "x"})
    assert r.status == 403
    tok = c.csrf("/cases/1")
    r = c.post("/cases/1/action", {"act": "note", "note": "x", "_csrf": tok})
    assert r.status in (302, 303)


def test_logout_revokes_cookie(login_as, app):
    from tests.conftest import Client
    c = login_as("audit")
    stolen = dict(c.cookies)
    assert c.get("/cases").status == 200
    c.get("/logout")
    thief = Client(app)
    thief.cookies = stolen
    r = thief.get("/cases")
    assert r.status in (302, 303), "ログアウト後も古い Cookie が使えてしまう"


def test_security_headers(login_as):
    c = login_as("audit")
    r = c.get("/cases")
    assert "default-src 'self'" in r.header("Content-Security-Policy")
    assert r.header("X-Frame-Options") == "SAMEORIGIN"
    assert r.header("X-Content-Type-Options") == "nosniff"
    assert r.header("Cache-Control") == "no-store"
    # CSP でブロックされるインラインスクリプト・javascript: URL を使っていないこと
    assert "onclick=" not in r.text and "javascript:" not in r.text


def test_handler_cannot_see_unrelated_case(login_as):
    from staffgate.models import Case
    from staffgate import services as sv
    c = login_as("kyouiku")
    u = User.get(User.login_id == "kyouiku")
    hidden = [x for x in Case.select() if not sv.can_view_case(u, x)]
    assert hidden, "テストの前提：教育研修室から見えない手続きがあること"
    assert c.get(f"/cases/{hidden[0].id}").status == 403


def test_role_restrictions(login_as):
    c = login_as("info")
    assert c.get("/users").status == 403
    assert c.get("/settings").status == 403
    assert c.get("/backup").status == 403
    assert c.get("/logs").status == 403
    a = login_as("audit")
    assert a.get("/logs").status == 200
    assert a.post("/cases/new", {"_csrf": a.csrf("/password")}).status == 403


def test_staff_user_limited(login_as):
    c = login_as("staff1")
    assert c.get("/me").status == 200
    assert c.get("/cases").status == 403
    assert c.get("/staff").status == 403


def test_completed_task_cannot_be_completed_twice(login_as):
    c = login_as("hr")
    t = (Task.select().where(Task.system.is_null(False) & Task.status.in_(["未着手", "対応中"])
                              & (Task.account_action != "")).first())
    case_id = t.case_id
    tok = c.csrf(f"/tasks/{t.id}")
    data = {"act": "complete", "_csrf": tok, "rec_number": "ID-1", "rec_confirmer": "確認者",
            "rec_note": "memo", "back": f"/cases/{case_id}"}
    before = AccountRecord.select().where(AccountRecord.task == t).count()
    c.request("POST", f"/tasks/{t.id}/action", data=data, files={"rec_photo": ("p.jpg", b"\xff\xd8\xff")})
    after1 = AccountRecord.select().where(AccountRecord.task == t).count()
    c.request("POST", f"/tasks/{t.id}/action", data=data, files={"rec_photo": ("p.jpg", b"\xff\xd8\xff")})
    after2 = AccountRecord.select().where(AccountRecord.task == t).count()
    assert after1 == before + 1
    assert after2 == after1, "完了済みタスクの再完了で台帳記録が重複した"


def test_upload_extension_rejected(login_as):
    c = login_as("hr")
    t = Task.select().where(Task.status == "未着手").first()
    tok = c.csrf(f"/tasks/{t.id}")
    r = c.request("POST", f"/tasks/{t.id}/action",
                  data={"act": "complete", "_csrf": tok, "rec_number": "1", "rec_confirmer": "a", "rec_note": "b"},
                  files={"rec_photo": ("evil.html", b"<script>alert(1)</script>")})
    assert r.status == 400


def test_request_body_limit(login_as, monkeypatch):
    from staffgate import conf
    monkeypatch.setattr(conf, "MAX_BODY", 100)
    c = login_as("hr")
    r = c.post("/cases/1/action", {"act": "note", "note": "x" * 500})
    assert r.status == 413


def test_settings_validation(login_as):
    from staffgate.models import get_setting
    c = login_as("admin")
    tok = c.csrf("/settings")
    vals = {k: get_setting(k) for k in ("hospital_name", "due_soon_days", "transfer_grace_days", "skip_closed_days",
                                         "closed_weekdays", "holidays", "session_minutes", "lock_threshold",
                                         "lock_minutes", "api_token")}
    vals.update({"_csrf": tok, "session_minutes": "abc"})
    c.post("/settings", vals)
    assert get_setting("session_minutes") != "abc"
    assert c.get("/").status == 200


def test_csv_formula_escaped_and_roundtrip():
    data = csvio.to_csv(["a", "b"], [["=1+1", "-x"], ["普通", None]])
    text = data.decode("utf-8-sig")
    assert "'=1+1" in text and "'-x" in text
    _, rows = csvio.read_rows(data)
    assert rows[0] == {"a": "=1+1", "b": "-x"}


def test_api_requires_token(client):
    assert client.get("/api/v1/health").status == 200
    assert client.get("/api/v1/accounts").status == 401
    from staffgate.models import get_setting
    tok = get_setting("api_token")
    r = client.get("/api/v1/accounts", headers={"Authorization": f"Bearer {tok}"})
    assert r.status == 200


def test_client_ip_ignores_xff_by_default(client, monkeypatch):
    from staffgate import conf
    from staffgate.models import AuditLog
    client.post("/login", {"login_id": "nobody", "password": "x"}, headers={"X-Forwarded-For": "6.6.6.6"})
    assert AuditLog.select().order_by(AuditLog.id.desc()).first().ip == "127.0.0.1"
    monkeypatch.setattr(conf, "TRUST_PROXY", True)
    client.post("/login", {"login_id": "nobody", "password": "x"},
                headers={"X-Forwarded-For": "6.6.6.6, 10.0.0.5"})
    assert AuditLog.select().order_by(AuditLog.id.desc()).first().ip == "10.0.0.5"


def test_backup_download_traversal(login_as):
    c = login_as("admin")
    assert c.get("/backup/download/staffgate-backup-..%5C..%5Csecret.key").status in (400, 404)


def test_password_hash_roundtrip():
    h = auth.hash_pw("Correct-Horse-1")
    assert auth.check_pw("Correct-Horse-1", h)
    assert not auth.check_pw("wrong", h)
    assert auth.pw_problem("short") and auth.pw_problem("alllowercaseletters")
    assert auth.pw_problem("Abcdefghij1") is None
