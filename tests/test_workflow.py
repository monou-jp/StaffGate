# SPDX-License-Identifier: AGPL-3.0-or-later
"""主要な業務フローと全画面の表示確認"""
import datetime as dt
import os
import zipfile

import pytest

from staffgate import services as sv
from staffgate.models import Case, Staff, Task, ProcTemplate

PAGES_HR = ["/", "/tasks", "/tasks?status=overdue", "/tasks?status=done", "/cases", "/cases?status=%E5%AE%8C%E4%BA%86",
            "/cases/new", "/staff", "/staff/new", "/accounts", "/lends", "/lends?status=retired", "/lends?print=1",
            "/documents", "/reports", "/reports?print=1", "/reports/audit", "/reports/audit?print=1",
            "/templates", "/masters", "/masters/system", "/masters/doctype", "/csv"]
PAGES_ADMIN = ["/users", "/settings", "/logs", "/backup"]


@pytest.mark.parametrize("path", PAGES_HR)
def test_pages_hr(login_as, path):
    c = login_as("hr")
    r = c.get(path)
    assert r.status == 200, (path, r.text[:300])


@pytest.mark.parametrize("path", PAGES_ADMIN)
def test_pages_admin(login_as, path):
    c = login_as("admin")
    assert c.get(path).status == 200


@pytest.mark.parametrize("login_id", ["info", "soumu", "nurse3", "audit"])
def test_dashboard_each_role(login_as, login_id):
    c = login_as(login_id)
    for p in ["/", "/tasks", "/cases", "/accounts", "/lends", "/documents", "/staff"]:
        assert c.get(p).status == 200, (login_id, p)


def test_detail_pages(login_as):
    c = login_as("hr")
    case = Case.select().first()
    task = Task.select().first()
    staff = Staff.select().first()
    tpl = ProcTemplate.select().first()
    for p in [f"/cases/{case.id}", f"/cases/{case.id}/print", f"/tasks/{task.id}", f"/staff/{staff.id}",
              f"/staff/{staff.id}/edit", f"/templates/{tpl.id}", f"/templates/{tpl.id}/items/new"]:
        assert c.get(p).status == 200, p


@pytest.mark.parametrize("what", ["staff", "lends", "accounts", "account_inventory", "movements", "cases",
                                  "tasks", "docs", "template_items"])
def test_csv_exports(login_as, what):
    c = login_as("audit")
    r = c.get(f"/csv/export/{what}")
    assert r.status == 200
    assert r.body.startswith(b"\xef\xbb\xbf")


def test_hire_case_flow(login_as):
    c = login_as("hr")
    tok = c.csrf("/cases/new")
    date = sv.today() + dt.timedelta(days=30)
    r = c.post("/cases/new", {"_csrf": tok, "kind": "hire", "event_date": date.isoformat(), "staff_mode": "new",
                              "staff_no": "T-90001", "name": "試験 太郎", "kana": "しけん たろう"})
    assert r.status in (302, 303), r.text[:500]
    case = Case.select().join(Staff).where(Staff.staff_no == "T-90001").get()
    tasks = list(case.tasks)
    assert tasks, "テンプレートからタスクが生成されていない"
    # 予定日変更で期限が再計算される
    old_due = {t.id: t.due_date for t in tasks}
    new_date = date + dt.timedelta(days=7)
    c.post(f"/cases/{case.id}/action", {"_csrf": tok, "act": "date", "event_date": new_date.isoformat()})
    changed = [t for t in Task.select().where(Task.case == case) if t.due_date != old_due[t.id]]
    assert changed
    # 未完了があると完了確認できない
    c.post(f"/cases/{case.id}/action", {"_csrf": tok, "act": "close"})
    assert Case.get_by_id(case.id).status == "進行中"
    # すべて対象外にしてから完了確認 → 職員情報に反映
    for t in Task.select().where(Task.case == case):
        c.post(f"/tasks/{t.id}/action", {"_csrf": tok, "act": "na", "rec_note": "テスト"})
    c.post(f"/cases/{case.id}/action", {"_csrf": tok, "act": "close"})
    assert Case.get_by_id(case.id).status == "完了"
    s = Staff.get(Staff.staff_no == "T-90001")
    assert s.status == "在籍" and s.hire_date == new_date
    # 完了済みの手続きは再度完了確認・取消できない（再開は可）
    c.post(f"/cases/{case.id}/action", {"_csrf": tok, "act": "cancel", "reason": "x"})
    assert Case.get_by_id(case.id).status == "完了"


def test_calc_due_skips_weekend():
    sat = dt.date(2026, 12, 19)
    assert sat.weekday() == 5
    assert sv.calc_due(sat, 0).weekday() == 4  # 金曜に前倒し


def test_account_warning_for_retired(app):
    warns = sv.account_warnings()
    assert any(w["type"] == "退職" for w in warns), "デモデータの未停止アカウント警告が出ていない"


def test_backup_and_restore(app, tmp_path):
    from staffgate import backup as bk
    from staffgate.app import DB_PATH, UPLOADS, BACKUPS
    p = bk.make_backup(DB_PATH, UPLOADS, BACKUPS, keep=5)
    assert os.path.exists(p)
    n = Staff.select().count()
    pre = bk.restore(p, DB_PATH, UPLOADS, BACKUPS)
    assert pre and os.path.exists(pre)
    assert Staff.select().count() == n
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("staffgate.db", b"x")
        z.writestr("../evil.txt", b"x")
    with pytest.raises(ValueError):
        bk.restore(str(bad), DB_PATH, UPLOADS, BACKUPS)


def test_subdirectory_links(app):
    from tests.conftest import Client
    c = Client(app, script_name="/staffgate")
    r = c.post("/login", {"login_id": "hr", "password": "demo-pass", "next": "/"})
    assert r.location == "/staffgate/"
    page = c.get("/cases").text
    assert 'href="/staffgate/static/' in page and 'href="/cases' not in page
    r = Client(app, script_name="/staffgate").get("/tasks")
    assert r.location.startswith("/staffgate/login?next=")


def test_migration_adds_missing_column(app):
    from staffgate.models import db, migrate_columns
    db.execute_sql('ALTER TABLE "user" DROP COLUMN "session_ver"')
    assert "session_ver" not in {c.name for c in db.get_columns("user")}
    migrate_columns()
    assert "session_ver" in {c.name for c in db.get_columns("user")}
