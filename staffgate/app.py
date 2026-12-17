# SPDX-License-Identifier: AGPL-3.0-or-later
"""StaffGate — 入職・退職・異動 手続き管理システム（Bottle アプリ本体）"""
import datetime as dt
import json
import os
import secrets
import uuid

from bottle import Bottle, request, response, redirect, abort, static_file, HTTPResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__, auth, conf, services as sv, csvio, backup as bk
from .auth import login_required, log, current_user
from .models import (
    db, init_db, now, Department, JobType, EmploymentType, SystemMaster, LendType, DocType,
    Staff, User, ProcTemplate, TemplateItem, Case, Task, AccountRecord, Lend, LendReminder,
    DocSubmission, AuditLog, ROLES, KINDS, DATE_LABEL, CATEGORIES, EXPANDS,
    RECORD_FIELDS, PHASES, STAFF_STATUS, TASK_STATUS, ACCOUNT_ACTIONS, LEND_STATUS, DOC_STATUS,
    CASE_STATUS, get_setting, set_setting, ids_of,
)

BASE = conf.BASE_DIR
DEMO = conf.DEMO
DEMO_RESET_HOURS = conf.DEMO_RESET_HOURS
DATA = conf.DATA_DIR
DB_PATH = conf.DB_PATH
UPLOADS = conf.UPLOADS_DIR
BACKUPS = conf.BACKUPS_DIR

MAX_UPLOAD = 10 * 1024 * 1024
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".pdf"}
VERSION = __version__

app = Bottle()
env = Environment(loader=FileSystemLoader(os.path.join(BASE, "templates")),
                  autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)


def _fmt_date(d, fmt="%Y-%m-%d"):
    if not d:
        return ""
    return d.strftime(fmt)


WEEK = "月火水木金土日"
env.filters["d"] = _fmt_date
env.filters["dw"] = lambda d: f"{d:%Y-%m-%d}（{WEEK[d.weekday()]}）" if d else ""
env.filters["dt"] = lambda d: d.strftime("%Y-%m-%d %H:%M") if d else ""
env.globals.update(
    ROLES=ROLES, KINDS=KINDS, DATE_LABEL=DATE_LABEL, CATEGORIES=CATEGORIES, EXPANDS=EXPANDS,
    RECORD_FIELDS=RECORD_FIELDS, PHASES=PHASES, STAFF_STATUS=STAFF_STATUS, TASK_STATUS=TASK_STATUS,
    ACCOUNT_ACTIONS=ACCOUNT_ACTIONS, LEND_STATUS=LEND_STATUS, DOC_STATUS=DOC_STATUS,
    CASE_STATUS=CASE_STATUS, VERSION=VERSION, ids_of=ids_of, SOURCE_URL=conf.SOURCE_URL,
)


_DENY_HTACCESS = """# StaffGate: data ディレクトリは Web から直接参照させない
<IfModule mod_authz_core.c>
    Require all denied
</IfModule>
<IfModule !mod_authz_core.c>
    Deny from all
</IfModule>
"""


def setup():
    os.makedirs(UPLOADS, exist_ok=True)
    os.makedirs(BACKUPS, exist_ok=True)
    # Apache（CGI 設置）で data/ が公開ディレクトリ内にある場合の多重防御
    ht = os.path.join(DATA, ".htaccess")
    if not os.path.exists(ht):
        try:
            with open(ht, "w", encoding="utf-8") as fh:
                fh.write(_DENY_HTACCESS)
        except OSError:
            pass
    init_db(DB_PATH)
    auth.load_secret(conf.SECRET_PATH)
    if DEMO and not User.select().exists():
        from .seed import seed_demo
        seed_demo()
        set_setting("demo_last_reset", now().isoformat())


def render(name, **ctx):
    u = current_user()
    t = sv.today()
    ctx.setdefault("user", u)
    ctx["csrf"] = auth.csrf_token() if u else ""
    ctx["today"] = t
    ctx["now"] = now()
    ctx["now_str"] = now().strftime("%Y-%m-%d %H:%M")
    ctx["hospital"] = get_setting("hospital_name")
    ctx["demo"] = DEMO
    ctx["path"] = request.path
    ctx["R"] = auth.root()
    ctx["flash"] = pop_flash()
    ctx["soon"] = t + dt.timedelta(days=int(get_setting("due_soon_days") or 3))
    if u and u.role != "staff":
        ctx["nav_my_overdue"] = my_tasks_query(u).where(Task.due_date < t).count()
    return env.get_template(name).render(**ctx)


def form():
    return request.forms.decode()


def flash(msg, kind="success"):
    response.set_cookie("sg_flash", json.dumps([kind, msg]), path="/", httponly=True)


def pop_flash():
    raw = request.get_cookie("sg_flash")
    if raw:
        response.delete_cookie("sg_flash", path="/")
        try:
            return json.loads(raw)
        except Exception:
            return None
    return None


def safe_path(url, default="/"):
    """オープンリダイレクト対策：同一サイト内の絶対パスだけを許可"""
    url = url or ""
    if (not url.startswith("/") or url.startswith("//") or "\\" in url
            or any(ord(ch) < 0x20 for ch in url)):
        return default
    return url


def go(url, msg=None, kind="success"):
    url = safe_path(url)
    if msg:
        flash(msg, kind)
    redirect(auth.url(url))


def get_or_404(model, id_):
    obj = model.get_or_none(model.id == id_)
    if obj is None:
        abort(404, "見つかりません")
    return obj


def fk(model, val):
    return model.get_or_none(model.id == int(val)) if val and str(val).isdigit() else None


def as_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def csv_response(data, filename, log_target):
    log("export", log_target, "", filename)
    response.content_type = "text/csv; charset=utf-8"
    from urllib.parse import quote
    response.set_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename)}")
    return data


def depts(handler_only=False):
    q = Department.select().where(Department.active == True)  # noqa: E712
    if handler_only:
        q = q.where(Department.is_handler == True)  # noqa: E712
    return list(q.order_by(Department.sort, Department.id))


def masters_all(model):
    return list(model.select().where(model.active == True).order_by(model.sort, model.id))  # noqa


@app.hook("before_request")
def _before():
    # リクエスト本文サイズの上限（巨大アップロードによるディスク・メモリ枯渇を防ぐ）
    limit = conf.MAX_RESTORE if request.path == "/backup" else conf.MAX_BODY
    if as_int(request.environ.get("CONTENT_LENGTH"), 0) > limit:
        abort(413, "送信データが大きすぎます")
    db.connect(reuse_if_open=True)
    if DEMO and request.path.startswith("/static/") is False:
        last = get_setting("demo_last_reset")
        try:
            last_dt = dt.datetime.fromisoformat(last) if last else None
        except ValueError:
            last_dt = None
        if last_dt is None or now() - last_dt > dt.timedelta(hours=DEMO_RESET_HOURS):
            from .seed import reset_demo
            reset_demo(UPLOADS)


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")


@app.hook("after_request")
def _after():
    response.set_header("X-Frame-Options", "SAMEORIGIN")
    response.set_header("X-Content-Type-Options", "nosniff")
    response.set_header("Referrer-Policy", "same-origin")
    response.set_header("Content-Security-Policy", CSP)
    response.set_header("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    if not request.path.startswith("/static/"):
        response.set_header("Cache-Control", "no-store")


@app.route("/static/<path:path>")
def static(path):
    return static_file(path, root=os.path.join(BASE, "static"))


# ================================================================= 認証
@app.get("/login")
def login_form():
    return render("login.html", next=safe_path(request.query.next), error=None, user=None)


@app.post("/login")
def login_post():
    f = form()
    u, err = auth.try_login(f.get("login_id", "").strip(), f.get("password", ""))
    if not u:
        return render("login.html", next=f.get("next", "/"), error=err, user=None)
    auth.start_session(u)
    nxt = safe_path(f.get("next", "/"))
    if u.role == "staff" and nxt == "/":
        nxt = "/me"
    redirect(auth.url(nxt))


@app.get("/logout")
def logout():
    u = current_user()
    if u:
        log("logout", "user", u.id)
        auth.revoke_sessions(u)  # 盗まれた Cookie もログアウト時点で無効にする
    auth.end_session()
    redirect(auth.url("/login"))


@app.route("/password", method=["GET", "POST"])
@login_required()
def password():
    u = current_user()
    err = None
    if request.method == "POST":
        f = form()
        if DEMO:
            err = "デモ用の共通アカウントはパスワードを変更できません"
        elif not auth.check_pw(f.get("current", ""), u.pw_hash):
            err = "現在のパスワードが違います"
        elif f.get("new") != f.get("new2"):
            err = "新しいパスワードが一致しません"
        else:
            err = auth.pw_problem(f.get("new", ""))
        if not err:
            u.pw_hash = auth.hash_pw(f["new"])
            u.must_change_pw = False
            u.save()
            log("update", "user", u.id, "パスワード変更")
            auth.start_session(u)
            go("/" if u.role != "staff" else "/me", "パスワードを変更しました")
    return render("password.html", error=err)


# ================================================================= ダッシュボード
def my_tasks_query(u, dept_id=None):
    q = (Task.select(Task, Case, Staff).join(Case).join(Staff)
         .where(Task.status.in_(["未着手", "対応中"]) & (Case.status == "進行中")))
    if dept_id:
        return q.where(Task.handler_dept == dept_id)
    if u.role in ("admin", "hr", "auditor") and not u.department_id:
        return q
    return q.where(Task.handler_dept == u.department_id)


@app.get("/")
@login_required()
def dashboard():
    u = current_user()
    if u.role == "staff":
        redirect(auth.url("/me"))
    t = sv.today()
    soon = t + dt.timedelta(days=int(get_setting("due_soon_days") or 3))
    mine = my_tasks_query(u)
    overdue = list(mine.where(Task.due_date < t).order_by(Task.due_date).limit(50))
    upcoming = list(mine.where((Task.due_date >= t) & (Task.due_date <= soon)).order_by(Task.due_date).limit(50))
    cases = sv.visible_cases(u).where(Case.status == "進行中").order_by(Case.event_date)
    coming = list(cases.where((Case.event_date >= t - dt.timedelta(days=7)) &
                              (Case.event_date <= t + dt.timedelta(days=30))).limit(30))
    warns = sv.account_warnings() if u.role in ("admin", "hr", "auditor") else \
        [w for w in sv.account_warnings() if w["system"].owner_dept_id == u.department_id]
    unret = [l for l in sv.unreturned_lends(retired_only=True)
             if u.role in ("admin", "hr", "auditor") or l.lend_type.owner_dept_id == u.department_id]
    progress = {c.id: sv.case_progress(c) for c in coming}
    return render("dashboard.html", overdue=overdue, upcoming=upcoming, coming=coming,
                  progress=progress, warns=warns[:10], warn_count=len(warns),
                  unret=unret[:10], unret_count=len(unret), active_cases=cases.count())


# ================================================================= タスク
@app.get("/tasks")
@login_required("admin", "hr", "manager", "handler", "auditor")
def task_list():
    u = current_user()
    q = request.query.decode()
    dept_id = as_int(q.get("dept")) or (None if u.role in ("admin", "hr", "auditor") else u.department_id)
    if u.role in ("manager", "handler"):
        dept_id = u.department_id
    st = q.get("status", "open")
    tq = (Task.select(Task, Case, Staff).join(Case).join(Staff).where(Case.status != "取消"))
    if dept_id:
        tq = tq.where(Task.handler_dept == dept_id)
    t = sv.today()
    if st == "open":
        tq = tq.where(Task.status.in_(["未着手", "対応中"]))
    elif st == "overdue":
        tq = tq.where(Task.status.in_(["未着手", "対応中"]) & (Task.due_date < t))
    elif st == "soon":
        soon = t + dt.timedelta(days=int(get_setting("due_soon_days") or 3))
        tq = tq.where(Task.status.in_(["未着手", "対応中"]) & (Task.due_date >= t) & (Task.due_date <= soon))
    elif st == "done":
        tq = tq.where(Task.status.in_(["完了", "対象外"]))
    if q.get("kind"):
        tq = tq.where(Case.kind == q.get("kind"))
    tasks = list(tq.order_by(Task.due_date, Task.id).limit(500))
    return render("tasks.html", tasks=tasks, depts=depts(handler_only=True), dept_id=dept_id, st=st,
                  kind=q.get("kind", ""), can_choose=u.role in ("admin", "hr", "auditor"))


def _task_guard(task, edit=False):
    u = current_user()
    if not sv.can_view_case(u, task.case):
        abort(403, "この手続きを表示する権限がありません")
    if edit and not sv.can_edit_task(u, task):
        abort(403, "このタスクを更新する権限がありません")


@app.get("/tasks/<tid:int>")
@login_required()
def task_detail(tid):
    task = get_or_404(Task, tid)
    u = current_user()
    if u.role == "staff":
        redirect(auth.url("/me"))
    _task_guard(task)
    log("view", "task", tid)
    acct = None
    if task.system_id:
        acct = sv.account_states(task.case.staff).get(task.system_id)
    return render("task.html", t=task, case=task.case, can_edit=sv.can_edit_task(u, task), acct=acct)


def _save_photo(upload):
    if not upload or not upload.filename:
        return ""
    ext = os.path.splitext(upload.raw_filename or upload.filename)[1].lower()
    if ext not in PHOTO_EXT:
        abort(400, "写真は jpg/png/gif/webp/heic/pdf のみ添付できます")
    name = f"{uuid.uuid4().hex}{ext}"
    path = os.path.join(UPLOADS, name)
    upload.save(path)
    if os.path.getsize(path) > MAX_UPLOAD:
        os.remove(path)
        abort(400, "ファイルが大きすぎます（10MBまで）")
    return name


@app.post("/tasks/<tid:int>/action")
@login_required()
def task_action(tid):
    task = get_or_404(Task, tid)
    _task_guard(task, edit=True)
    u = current_user()
    f = form()
    act = f.get("act")
    back = safe_path(f.get("back"), f"/tasks/{tid}")
    if task.case.status != "進行中" and u.role not in ("admin", "hr"):
        go(back, "この手続きは完了または取消済みです", "warning")
    if act in ("complete", "progress", "na") and not task.is_open:
        go(back, "このタスクは既に完了または対象外です（再度処理する場合は差し戻してください）", "warning")
    if act == "reopen" and task.is_open:
        go(back, "このタスクは未完了です", "warning")
    if act == "complete":
        upload = request.files.get("rec_photo")
        has_photo = bool(upload and upload.filename)
        miss = sv.missing_required(task, f, has_photo)
        if miss:
            go(back, "完了に必要な記録が不足しています：" + "・".join(miss), "danger")
        data = dict(f)
        if has_photo:
            data["rec_photo"] = _save_photo(upload)
        sv.complete_task(task, u, data)
        log("update", "task", tid, f"完了 {task.title}")
        go(back, f"「{task.title}」を完了にしました")
    elif act == "progress":
        task.status = "対応中"
        task.updated_at = now()
        task.save()
        log("update", "task", tid, "対応中")
        go(back, "対応中にしました")
    elif act == "na":
        reason = f.get("rec_note", "").strip()
        if not reason:
            go(back, "対象外にする理由を入力してください", "danger")
        task.status = "対象外"
        task.rec_note = reason
        task.done_at = now()
        task.done_by = u
        task.updated_at = now()
        task.save()
        log("update", "task", tid, f"対象外: {reason}")
        go(back, "対象外にしました")
    elif act == "reopen":
        task.status = "未着手"
        task.done_at = None
        task.done_by = None
        task.updated_at = now()
        task.save()
        log("update", "task", tid, "差し戻し（未着手へ）")
        go(back, "未着手に戻しました。台帳に記録済みの内容は必要に応じて訂正してください", "warning")
    elif act == "due" and u.role in ("admin", "hr"):
        d = sv.parse_date(f.get("due_date"))
        if not d:
            go(back, "期限の日付が不正です", "danger")
        task.due_date = d
        task.due_manual = True
        task.save()
        log("update", "task", tid, f"期限変更 {d}")
        go(back, "期限を変更しました（以後の自動再計算対象外）")
    abort(400)


@app.get("/files/<name>")
@login_required()
def file_get(name):
    task = Task.get_or_none(Task.rec_photo == name)
    if not task:
        abort(404)
    u = current_user()
    if u.role == "staff":
        abort(403)
    _task_guard(task)
    log("view", "file", task.id, name)
    return static_file(name, root=UPLOADS)


# ================================================================= 手続き（ケース）
@app.get("/cases")
@login_required("admin", "hr", "manager", "handler", "auditor")
def case_list():
    u = current_user()
    q = request.query.decode()
    cq = sv.visible_cases(u)
    st = q.get("status", "進行中")
    if st:
        cq = cq.where(Case.status == st)
    if q.get("kind"):
        cq = cq.where(Case.kind == q.get("kind"))
    if q.get("q"):
        kw = q.get("q")
        cq = cq.where(Staff.name.contains(kw) | Staff.staff_no.contains(kw) | Staff.kana.contains(kw))
    cases = list(cq.order_by(Case.event_date.desc() if st != "進行中" else Case.event_date).limit(300))
    prog = {c.id: sv.case_progress(c) for c in cases}
    used = set()
    for p in prog.values():
        used.update(k for k, v in p["by_dept"].items() if v["total"])
    handler_depts = [d for d in depts() if d.name in used]
    return render("cases.html", cases=cases, prog=prog, st=st, kind=q.get("kind", ""), kw=q.get("q", ""),
                  handler_depts=handler_depts)


@app.route("/cases/new", method=["GET", "POST"])
@login_required("admin", "hr")
def case_new():
    u = current_user()
    err = None
    q = request.query.decode()
    f = form() if request.method == "POST" else {}
    if request.method == "POST":
        kind = f.get("kind")
        date = sv.parse_date(f.get("event_date"))
        if kind not in KINDS or not date:
            err = "手続きの種類と予定日は必須です"
        staff = None
        if not err:
            if f.get("staff_mode") == "new":
                no, name = f.get("staff_no", "").strip(), f.get("name", "").strip()
                if not no or not name:
                    err = "新規職員の職員番号と氏名は必須です"
                elif Staff.get_or_none(Staff.staff_no == no):
                    err = f"職員番号 {no} は既に登録されています"
            else:
                staff = fk(Staff, f.get("staff_id"))
                if not staff:
                    err = "対象職員を選択してください"
        tpl = sv.pick_template(kind, date) if not err else None
        if not err and not tpl:
            err = f"{KINDS[kind]}の手続きテンプレートで、{date} に適用できる版がありません"
        if not err and staff and Case.select().where((Case.staff == staff) & (Case.kind == kind) &
                                                    (Case.status == "進行中")).exists():
            err = f"{staff.name} さんには進行中の{KINDS[kind]}手続きがあります"
        if not err and kind == "transfer" and not fk(Department, f.get("to_dept")):
            err = "異動先を選択してください"
        if not err:
            with db.atomic():
                if staff is None:
                    staff = Staff.create(
                        staff_no=f["staff_no"].strip(), name=f["name"].strip(), kana=f.get("kana", "").strip(),
                        department=fk(Department, f.get("department")), job_type=fk(JobType, f.get("job_type")),
                        emp_type=fk(EmploymentType, f.get("emp_type")), status="入職予定",
                        hire_date=date if kind == "hire" else None,
                    )
                    log("create", "staff", staff.id, staff.name)
                if kind == "retire":
                    staff.retire_date = date
                    staff.save()
                c = Case.create(staff=staff, kind=kind, event_date=date, template=tpl,
                                from_dept=staff.department if kind == "transfer" else None,
                                to_dept=fk(Department, f.get("to_dept")) if kind == "transfer" else None,
                                note=f.get("note", ""), created_by=u)
                n = sv.generate_tasks(c)
            log("create", "case", c.id, f"{KINDS[kind]} {staff.name} {date} タスク{n}件")
            go(f"/cases/{c.id}", f"手続きを登録し、タスクを{n}件作成しました")
    staff_list = list(Staff.select().where(Staff.status != "退職").order_by(Staff.staff_no))
    return render("case_new.html", err=err, f=f, staff_list=staff_list, depts=depts(),
                  jobs=masters_all(JobType), emps=masters_all(EmploymentType),
                  pre_kind=q.get("kind", ""), pre_staff=as_int(q.get("staff")))


@app.get("/cases/<cid:int>")
@login_required("admin", "hr", "manager", "handler", "auditor")
def case_detail(cid):
    c = get_or_404(Case, cid)
    u = current_user()
    if not sv.can_view_case(u, c):
        abort(403, "この手続きを表示する権限がありません")
    log("view", "case", cid, c.staff.name)
    tasks = list(Task.select().where(Task.case == c).order_by(Task.due_date, Task.sort, Task.id))
    editable = {t.id for t in tasks if sv.can_edit_task(u, t)}
    return render("case.html", c=c, tasks=tasks, prog=sv.case_progress(c), editable=editable,
                  depts=depts(), handler_depts=depts(handler_only=True),
                  systems=masters_all(SystemMaster), lendtypes=masters_all(LendType))


@app.post("/cases/<cid:int>/action")
@login_required("admin", "hr")
def case_action(cid):
    c = get_or_404(Case, cid)
    u = current_user()
    f = form()
    act = f.get("act")
    back = f"/cases/{cid}"
    if act == "date":
        d = sv.parse_date(f.get("event_date"))
        if not d:
            go(back, "日付が不正です", "danger")
        old = c.event_date
        c.event_date = d
        if c.kind == "transfer" and fk(Department, f.get("to_dept")):
            c.to_dept = fk(Department, f.get("to_dept"))
        c.save()
        if c.kind == "retire":
            c.staff.retire_date = d
            c.staff.save()
        elif c.kind == "hire" and c.staff.status == "入職予定":
            c.staff.hire_date = d
            c.staff.save()
        n = sv.recalc_case(c)
        log("update", "case", cid, f"予定日変更 {old}→{d} 期限再計算{n}件")
        go(back, f"予定日を変更し、未完了タスク{n}件の期限を再計算しました")
    elif act == "close":
        if c.status != "進行中":
            go(back, "進行中の手続きだけ完了確認できます", "warning")
        if sv.case_progress(c)["open"] > 0:
            go(back, "未完了のタスクがあるため完了確認できません", "danger")
        sv.close_case(c, u)
        log("update", "case", cid, "完了確認・職員情報へ反映")
        go(back, "完了確認しました。職員情報に反映しました")
    elif act == "cancel":
        if c.status != "進行中":
            go(back, "進行中の手続きだけ取消できます", "warning")
        c.status = "取消"
        c.note = (c.note + "\n" if c.note else "") + f"取消理由: {f.get('reason', '')}"
        c.save()
        log("update", "case", cid, f"取消 {f.get('reason', '')}")
        go(back, "手続きを取消しました", "warning")
    elif act == "reopen":
        if c.status == "進行中":
            go(back, "この手続きは進行中です", "warning")
        c.status = "進行中"
        c.closed_at = None
        c.closed_by = None
        c.save()
        log("update", "case", cid, "再開")
        go(back, "手続きを再開しました（職員情報は自動では戻りません）", "warning")
    elif act == "note":
        c.note = f.get("note", "")
        c.save()
        log("update", "case", cid, "備考更新")
        go(back, "備考を保存しました")
    elif act == "add_task":
        title = f.get("title", "").strip()
        if not title:
            go(back, "項目名を入力してください", "danger")
        is_self = f.get("handler") == "self"
        offset = as_int(f.get("offset_days"))
        Task.create(case=c, title=title, description=f.get("description", ""), category=f.get("category", "other"),
                    handler_dept=None if is_self else fk(Department, f.get("handler")), is_self=is_self,
                    offset_days=offset, due_date=sv.calc_due(c.event_date, offset),
                    system=fk(SystemMaster, f.get("system")),
                    account_action=f.get("account_action") if f.get("account_action") in ACCOUNT_ACTIONS else "",
                    lend_type=fk(LendType, f.get("lend_type")), staff_visible=is_self or bool(f.get("staff_visible")),
                    phase=f.get("phase", ""), required=",".join(request.forms.getall("required")), sort=999)
        log("create", "task", "", f"個別追加 {title} case={cid}")
        go(back, "タスクを追加しました")
    elif act == "regen":
        # テンプレート変更・アカウント追加後に、不足分（未生成の項目）だけ追加
        existing = list(c.tasks)
        ids = {t.id for t in existing}
        keys = {(t.item_id, t.system_id, t.lend_id) for t in existing}
        added = 0
        with db.atomic():
            sv.generate_tasks(c)
            for t in Task.select().where(Task.case == c).order_by(Task.id):
                if t.id in ids:
                    continue
                key = (t.item_id, t.system_id, t.lend_id)
                if key in keys:
                    t.delete_instance()
                else:
                    keys.add(key)
                    added += 1
        log("update", "case", cid, f"テンプレートから不足タスクを追加 {added}件")
        go(back, f"テンプレートから不足しているタスクを{added}件追加しました")
    abort(400)


@app.get("/cases/<cid:int>/print")
@login_required("admin", "hr", "manager", "handler", "auditor")
def case_print(cid):
    c = get_or_404(Case, cid)
    if not sv.can_view_case(current_user(), c):
        abort(403)
    log("print", "case", cid, c.staff.name)
    tasks = list(Task.select().where(Task.case == c).order_by(Task.due_date, Task.sort, Task.id))
    return render("print_case.html", c=c, tasks=tasks, prog=sv.case_progress(c))


# ================================================================= 職員
@app.get("/staff")
@login_required("admin", "hr", "manager", "handler", "auditor")
def staff_list():
    u = current_user()
    q = request.query.decode()
    sq = sv.visible_staff(u)
    st = q.get("status", "")
    if st:
        sq = sq.where(Staff.status == st)
    if q.get("dept"):
        sq = sq.where(Staff.department == as_int(q.get("dept")))
    if q.get("q"):
        kw = q.get("q")
        sq = sq.where(Staff.name.contains(kw) | Staff.staff_no.contains(kw) | Staff.kana.contains(kw))
    rows = list(sq.order_by(Staff.staff_no).limit(1000))
    log("view", "staff_list", "", f"件数{len(rows)}")
    return render("staff_list.html", rows=rows, st=st, dept=as_int(q.get("dept")), kw=q.get("q", ""), depts=depts())


def _staff_guard(s):
    u = current_user()
    if not sv.visible_staff(u).where(Staff.id == s.id).exists():
        abort(403, "この職員の情報を表示する権限がありません")


@app.get("/staff/<sid:int>")
@login_required("admin", "hr", "manager", "handler", "auditor")
def staff_detail(sid):
    s = get_or_404(Staff, sid)
    _staff_guard(s)
    u = current_user()
    log("view", "staff", sid, s.name)
    full = u.role in ("admin", "hr", "auditor")
    states = sv.account_states(s)
    acct_hist = list(AccountRecord.select().where(AccountRecord.staff == s)
                     .order_by(AccountRecord.action_date.desc(), AccountRecord.id.desc()))
    lends = list(Lend.select().where(Lend.staff == s).order_by(Lend.status, Lend.lent_date.desc()))
    if not full:
        states = {k: v for k, v in states.items() if v.system.owner_dept_id == u.department_id}
        acct_hist = [r for r in acct_hist if r.system.owner_dept_id == u.department_id]
        lends = [l for l in lends if l.lend_type.owner_dept_id == u.department_id or u.role == "manager"]
    docs = list(DocSubmission.select().where(DocSubmission.staff == s).join(DocType).order_by(DocType.sort))
    cases = list(sv.visible_cases(u).where(Case.staff == s).order_by(Case.event_date.desc()))
    login = User.get_or_none(User.staff == s)
    return render("staff.html", s=s, states=states, acct_hist=acct_hist, lends=lends, docs=docs,
                  cases=cases, login=login, full=full, show_docs=full or u.role == "manager")


@app.route("/staff/new", method=["GET", "POST"])
@app.route("/staff/<sid:int>/edit", method=["GET", "POST"])
@login_required("admin", "hr")
def staff_edit(sid=None):
    s = get_or_404(Staff, sid) if sid else None
    err = None
    if request.method == "POST":
        f = form()
        no, name = f.get("staff_no", "").strip(), f.get("name", "").strip()
        dup = Staff.get_or_none(Staff.staff_no == no)
        if not no or not name:
            err = "職員番号と氏名は必須です"
        elif dup and (s is None or dup.id != s.id):
            err = "その職員番号は既に使われています"
        else:
            data = dict(staff_no=no, name=name, kana=f.get("kana", "").strip(),
                        department=fk(Department, f.get("department")), job_type=fk(JobType, f.get("job_type")),
                        emp_type=fk(EmploymentType, f.get("emp_type")),
                        status=f.get("status") if f.get("status") in STAFF_STATUS else "在籍",
                        hire_date=sv.parse_date(f.get("hire_date")), retire_date=sv.parse_date(f.get("retire_date")),
                        designated_role=f.get("designated_role", "").strip(), note=f.get("note", ""))
            if s:
                changes = [k for k, v in data.items() if getattr(s, k) != v]
                for k, v in data.items():
                    setattr(s, k, v)
                s.updated_at = now()
                s.save()
                log("update", "staff", s.id, "変更: " + ",".join(changes))
            else:
                s = Staff.create(**data)
                log("create", "staff", s.id, s.name)
            go(f"/staff/{s.id}", "保存しました")
    return render("staff_edit.html", s=s, err=err, depts=depts(), jobs=masters_all(JobType),
                  emps=masters_all(EmploymentType))


@app.post("/staff/<sid:int>/login")
@login_required("admin", "hr")
def staff_login(sid):
    s = get_or_404(Staff, sid)
    u = User.get_or_none(User.staff == s)
    pw = auth.random_pw()
    if u:
        u.pw_hash = auth.hash_pw(pw)
        u.must_change_pw = True
        u.active = True
        u.save()
        log("update", "user", u.id, f"本人用ログイン再発行 {s.name}")
    else:
        lid = f"s{s.staff_no}"
        if User.get_or_none(User.login_id == lid):
            lid = f"s{s.staff_no}-{secrets.token_hex(2)}"
        u = User.create(login_id=lid, name=s.name, pw_hash=auth.hash_pw(pw), role="staff", staff=s,
                        must_change_pw=True)
        log("create", "user", u.id, f"本人用ログイン発行 {s.name}")
    return render("issued.html", login_id=u.login_id, pw=pw, back=f"/staff/{sid}", who=s.name)


# ================================================================= 本人向け
@app.route("/me", method=["GET", "POST"])
@login_required()
def me():
    u = current_user()
    if not u.staff_id:
        return render("me_none.html")
    s = u.staff
    if request.method == "POST":
        t = get_or_404(Task, as_int(form().get("task_id")))
        if not (t.is_self and t.case.staff_id == s.id and t.case.status == "進行中"):
            abort(403)
        if form().get("act") == "undo":
            t.status = "未着手"
            t.done_at = None
            t.done_by = None
        else:
            t.status = "完了"
            t.done_at = now()
            t.done_by = u
        t.save()
        log("update", "task", t.id, f"本人チェック {t.status}")
        redirect(auth.url("/me"))
    log("view", "me", s.id)
    cases = list(Case.select().where((Case.staff == s) & (Case.status == "進行中")).order_by(Case.event_date))
    tasks = list(Task.select().join(Case).where((Case.staff == s) & (Case.status == "進行中") &
                                                (Task.staff_visible == True))  # noqa
                 .order_by(Task.due_date, Task.sort))
    docs = list(DocSubmission.select().where(DocSubmission.staff == s).join(DocType).order_by(DocType.sort))
    lends = list(Lend.select().where((Lend.staff == s) & (Lend.status == "貸与中")))
    accts = [r for r in sv.account_states(s).values() if r.action != "停止"]
    return render("me.html", s=s, cases=cases, tasks=tasks, docs=docs, lends=lends, accts=accts)


# ================================================================= アカウント
@app.get("/accounts")
@login_required("admin", "hr", "manager", "handler", "auditor")
def accounts():
    u = current_user()
    q = request.query.decode()
    full = u.role in ("admin", "hr", "auditor")
    warns = sv.account_warnings()
    if not full:
        warns = [w for w in warns if w["system"].owner_dept_id == u.department_id]
    rq = (AccountRecord.select(AccountRecord, Staff, SystemMaster).join(Staff)
          .switch(AccountRecord).join(SystemMaster))
    if not full:
        rq = rq.where(SystemMaster.owner_dept == u.department_id)
    if q.get("system"):
        rq = rq.where(AccountRecord.system == as_int(q.get("system")))
    if q.get("q"):
        kw = q.get("q")
        rq = rq.where(Staff.name.contains(kw) | Staff.staff_no.contains(kw) | AccountRecord.account_id.contains(kw))
    recs = list(rq.order_by(AccountRecord.action_date.desc(), AccountRecord.id.desc()).limit(300))
    log("view", "accounts", "", "")
    systems = masters_all(SystemMaster) if full else sv.editable_systems(u)
    return render("accounts.html", warns=warns, recs=recs, systems=systems,
                  editable=sv.editable_systems(u), sys_id=as_int(q.get("system")), kw=q.get("q", ""),
                  staff_all=list(Staff.select().order_by(Staff.staff_no)))


@app.post("/accounts/new")
@login_required("admin", "hr", "manager", "handler")
def account_new():
    u = current_user()
    f = form()
    sysm = fk(SystemMaster, f.get("system"))
    s = fk(Staff, f.get("staff_id"))
    back = safe_path(f.get("back"), "/accounts")
    if not sysm or not s or f.get("action") not in ACCOUNT_ACTIONS:
        go(back, "職員・システム・操作は必須です", "danger")
    if not sv.can_edit_system(u, sysm):
        abort(403, "このシステムの記録権限がありません")
    d = sv.parse_date(f.get("action_date")) or sv.today()
    r = AccountRecord.create(staff=s, system=sysm, action=f["action"],
                             account_id=f.get("account_id", "").strip() or sv._last_account_id(s, sysm),
                             privilege=f.get("privilege", "").strip(), action_date=d,
                             note=f.get("note", ""), recorded_by=u)
    log("create", "account", r.id, f"{s.name} {sysm.name} {r.action}")
    go(back, f"{s.name}：{sysm.name} の「{r.action}」を記録しました")


# ================================================================= 貸与物
@app.get("/lends")
@login_required("admin", "hr", "manager", "handler", "auditor")
def lends():
    u = current_user()
    q = request.query.decode()
    full = u.role in ("admin", "hr", "auditor")
    lq = Lend.select(Lend, Staff, LendType).join(Staff).switch(Lend).join(LendType)
    if not full:
        lq = lq.where(LendType.owner_dept == u.department_id)
    st = q.get("status", "貸与中")
    if st == "retired":
        ids = [l.id for l in sv.unreturned_lends(retired_only=True)]
        lq = lq.where(Lend.id.in_(ids or [0]))
    elif st:
        lq = lq.where(Lend.status == st)
    if q.get("type"):
        lq = lq.where(Lend.lend_type == as_int(q.get("type")))
    if q.get("q"):
        kw = q.get("q")
        lq = lq.where(Staff.name.contains(kw) | Staff.staff_no.contains(kw) | Lend.item_no.contains(kw))
    rows = list(lq.order_by(Staff.staff_no, LendType.sort).limit(1000))
    log("view", "lends", "", st)
    types = masters_all(LendType)
    editable = [t for t in types if sv.can_edit_lendtype(u, t)]
    if request.query.get("print"):
        return render("print_lends.html", rows=rows, st=st)
    return render("lends.html", rows=rows, st=st, types=types, editable=editable, type_id=as_int(q.get("type")),
                  kw=q.get("q", ""), staff_all=list(Staff.select().where(Staff.status != "退職").order_by(Staff.staff_no)),
                  editable_ids={t.id for t in editable})


@app.post("/lends/new")
@login_required("admin", "hr", "manager", "handler")
def lend_new():
    u = current_user()
    f = form()
    lt = fk(LendType, f.get("lend_type"))
    s = fk(Staff, f.get("staff_id"))
    back = safe_path(f.get("back"), "/lends")
    if not lt or not s:
        go(back, "職員と種別は必須です", "danger")
    if not sv.can_edit_lendtype(u, lt):
        abort(403)
    if lt.needs_number and not f.get("item_no", "").strip():
        go(back, f"{lt.name}は管理番号が必須です", "danger")
    l = Lend.create(staff=s, lend_type=lt, item_no=f.get("item_no", "").strip(),
                    lent_date=sv.parse_date(f.get("lent_date")) or sv.today(), note=f.get("note", ""), recorded_by=u)
    log("create", "lend", l.id, f"{s.name} {lt.name} {l.item_no}")
    go(back, "貸与を記録しました")


@app.post("/lends/<lid:int>/action")
@login_required("admin", "hr", "manager", "handler")
def lend_action(lid):
    l = get_or_404(Lend, lid)
    u = current_user()
    if not sv.can_edit_lendtype(u, l.lend_type):
        abort(403)
    f = form()
    back = safe_path(f.get("back"), "/lends")
    act = f.get("act")
    d = sv.parse_date(f.get("date")) or sv.today()
    if act in ("返却済", "紛失", "返却不要"):
        l.status = act
        if act == "返却済":
            l.returned_date = d
        if f.get("note"):
            l.note = (l.note + "\n" if l.note else "") + f"{d} {act}: {f.get('note')}"
        l.recorded_by = u
        l.updated_at = now()
        l.save()
        log("update", "lend", lid, act)
        go(back, f"{l.lend_type.name}を「{act}」にしました")
    elif act == "remind":
        LendReminder.create(lend=l, remind_date=d, method=f.get("method", ""), note=f.get("note", ""), recorded_by=u)
        log("create", "lend_reminder", lid, f.get("method", ""))
        go(back, "督促を記録しました")
    elif act == "undo":
        l.status = "貸与中"
        l.returned_date = None
        l.save()
        log("update", "lend", lid, "貸与中に戻す")
        go(back, "貸与中に戻しました", "warning")
    abort(400)


# ================================================================= 提出書類
@app.get("/documents")
@login_required("admin", "hr", "manager", "handler", "auditor")
def documents():
    u = current_user()
    q = request.query.decode()
    full = u.role in ("admin", "hr", "auditor")
    dq = DocSubmission.select(DocSubmission, Staff, DocType).join(Staff).switch(DocSubmission).join(DocType)
    if not full:
        dq = dq.where(DocType.owner_dept == u.department_id)
    st = q.get("status", "未提出")
    if st:
        dq = dq.where(DocSubmission.status == st)
    if q.get("type"):
        dq = dq.where(DocSubmission.doc_type == as_int(q.get("type")))
    rows = list(dq.order_by(Staff.staff_no, DocType.sort).limit(1000))
    log("view", "documents", "", st)
    return render("documents.html", rows=rows, st=st, types=masters_all(DocType), type_id=as_int(q.get("type")),
                  can_edit=lambda d: full and u.role != "auditor" or d.doc_type.owner_dept_id == u.department_id)


@app.post("/documents/<did:int>")
@login_required("admin", "hr", "manager", "handler")
def document_update(did):
    d = get_or_404(DocSubmission, did)
    u = current_user()
    if u.role not in ("admin", "hr") and d.doc_type.owner_dept_id != u.department_id:
        abort(403)
    f = form()
    if f.get("status") in DOC_STATUS:
        d.status = f["status"]
    d.submitted_date = sv.parse_date(f.get("submitted_date")) or (sv.today() if d.status in ("提出済", "確認済") and not d.submitted_date else d.submitted_date)
    if d.status == "確認済" and not d.confirmed_by:
        d.confirmed_by = u.name
    d.note = f.get("note", d.note)
    d.updated_at = now()
    d.save()
    log("update", "document", did, f"{d.staff.name} {d.doc_type.name} {d.status}")
    go(safe_path(f.get("back"), "/documents"), "提出状況を更新しました")


# ================================================================= 帳票
def _period():
    q = request.query.decode()
    t = sv.today()
    start = sv.parse_date(q.get("from")) or dt.date(t.year if t.month >= 4 else t.year - 1, 4, 1)
    end = sv.parse_date(q.get("to")) or t + dt.timedelta(days=60)
    return start, end


@app.get("/reports")
@login_required("admin", "hr", "auditor")
def reports():
    start, end = _period()
    cq = Case.select(Case, Staff).join(Staff).where((Case.event_date >= start) & (Case.event_date <= end) &
                                                    (Case.status != "取消"))
    cases = list(cq.order_by(Case.event_date))
    summary = {}
    t = sv.today()
    prog = {}
    for c in cases:
        p = sv.case_progress(c)
        prog[c.id] = p
        s = summary.setdefault(c.kind, {"cases": 0, "closed": 0, "open_tasks": 0, "overdue": 0, "late_cases": 0})
        s["cases"] += 1
        s["closed"] += c.status == "完了"
        s["open_tasks"] += p["open"]
        s["overdue"] += p["overdue"]
        s["late_cases"] += 1 if (c.status != "完了" and c.event_date < t) else 0
    incomplete = [c for c in cases if prog[c.id]["open"] > 0]
    open_tasks = {c.id: [x for x in c.tasks if x.is_open] for c in incomplete}
    log("view", "report", "", f"{start}〜{end}")
    if request.query.get("csv"):
        rows = []
        for c in incomplete:
            for x in open_tasks[c.id]:
                rows.append([KINDS[c.kind], c.event_date, c.staff.staff_no, c.staff.name, x.title,
                             "本人" if x.is_self else (x.handler_dept.name if x.handler_dept else ""), x.due_date, x.status])
        data = csvio.to_csv(["種類", "予定日", "職員番号", "氏名", "未完了項目", "担当", "期限", "状態"], rows)
        return csv_response(data, f"未完了一覧_{start}_{end}.csv", "report")
    tpl = "print_report.html" if request.query.get("print") else "reports.html"
    return render(tpl, start=start, end=end, cases=cases, summary=summary, prog=prog,
                  incomplete=incomplete, open_tasks=open_tasks)


def audit_rows(start, end):
    rc = list(Case.select(Case, Staff).join(Staff).where(
        (Case.kind == "retire") & (Case.status != "取消") & (Case.event_date >= start) & (Case.event_date <= end))
        .order_by(Case.event_date))
    seen = {c.staff_id for c in rc}
    extra = Staff.select().where((Staff.status == "退職") & (Staff.retire_date >= start) & (Staff.retire_date <= end))
    entries = [(c.staff, c.event_date) for c in rc] + [(s, s.retire_date) for s in extra if s.id not in seen]
    out = []
    for s, rdate in entries:
        recs = list(AccountRecord.select().where(AccountRecord.staff == s).order_by(AccountRecord.action_date, AccountRecord.id))
        by_sys = {}
        for r in recs:
            by_sys.setdefault(r.system_id, []).append(r)
        accts = []
        for sid_, lst in by_sys.items():
            last = lst[-1]
            stop = next((r for r in reversed(lst) if r.action == "停止"), None)
            stopped = last.action == "停止"
            accts.append({"system": last.system, "account_id": next((r.account_id for r in reversed(lst) if r.account_id), ""),
                          "stop_date": stop.action_date if stopped else None,
                          "lag": (stop.action_date - rdate).days if stopped and rdate else None,
                          "recorded_by": stop.recorded_by.name if stopped and stop.recorded_by else ""})
        accts.sort(key=lambda a: a["system"].sort)
        ls = list(Lend.select().where(Lend.staff == s).order_by(Lend.lend_type))
        out.append({"staff": s, "retire": rdate, "accounts": accts, "lends": ls})
    return out


@app.get("/reports/audit")
@login_required("admin", "hr", "auditor")
def report_audit():
    start, end = _period()
    if not request.query.get("from"):
        start = sv.today() - dt.timedelta(days=365)
        end = sv.today()
    rows = audit_rows(start, end)
    log("view", "audit_report", "", f"{start}〜{end}")
    if request.query.get("csv"):
        out = []
        for r in rows:
            s = r["staff"]
            for a in r["accounts"]:
                out.append([s.staff_no, s.name, r["retire"], "アカウント", a["system"].name, a["account_id"],
                            a["stop_date"] or "未停止", a["lag"] if a["lag"] is not None else "", a["recorded_by"]])
            for l in r["lends"]:
                out.append([s.staff_no, s.name, r["retire"], "貸与物", l.lend_type.name, l.item_no,
                            l.returned_date or l.status, (l.returned_date - r["retire"]).days if l.returned_date and r["retire"] else "", ""])
        data = csvio.to_csv(["職員番号", "氏名", "退職日", "区分", "システム/種別", "ID/管理番号", "停止日/返却日", "退職日からの日数", "記録者"], out)
        return csv_response(data, f"退職者監査一覧_{start}_{end}.csv", "audit_report")
    tpl = "print_audit.html" if request.query.get("print") else "audit.html"
    return render(tpl, rows=rows, start=start, end=end)


# ================================================================= テンプレート
@app.get("/templates")
@login_required("admin", "hr", "auditor")
def templates():
    rows = list(ProcTemplate.select().order_by(ProcTemplate.kind, ProcTemplate.valid_from.desc()))
    counts = {t.id: t.items.count() for t in rows}
    return render("templates.html", rows=rows, counts=counts)


@app.post("/templates/new")
@login_required("admin", "hr")
def template_new():
    f = form()
    if f.get("kind") not in KINDS:
        go("/templates", "種類を選択してください", "danger")
    t = ProcTemplate.create(kind=f["kind"], name=f.get("name") or f"{KINDS[f['kind']]}手続き",
                            version_label=f.get("version_label", "第1版"),
                            valid_from=sv.parse_date(f.get("valid_from")) or dt.date(2000, 1, 1))
    log("create", "template", t.id, t.name)
    go(f"/templates/{t.id}", "テンプレートを作成しました")


@app.get("/templates/<tid:int>")
@login_required("admin", "hr", "auditor")
def template_detail(tid):
    t = get_or_404(ProcTemplate, tid)
    items = list(TemplateItem.select().where(TemplateItem.template == t).order_by(TemplateItem.sort, TemplateItem.id))
    others = list(ProcTemplate.select().where((ProcTemplate.kind == t.kind) & (ProcTemplate.id != t.id))
                  .order_by(ProcTemplate.valid_from.desc()))
    used = Case.select().where(Case.template == t).count()
    return render("template.html", t=t, items=items, others=others, used=used,
                  dept_map={d.id: d.name for d in Department.select()},
                  job_map={d.id: d.name for d in JobType.select()},
                  emp_map={d.id: d.name for d in EmploymentType.select()})


@app.post("/templates/<tid:int>")
@login_required("admin", "hr")
def template_update(tid):
    t = get_or_404(ProcTemplate, tid)
    f = form()
    if f.get("act") == "clone":
        vf = sv.parse_date(f.get("valid_from"))
        if not vf or vf <= t.valid_from:
            go(f"/templates/{tid}", "新しい版の適用開始日は、現在の版の開始日より後にしてください", "danger")
        with db.atomic():
            new = ProcTemplate.create(kind=t.kind, name=t.name, version_label=f.get("version_label") or "新版",
                                      valid_from=vf, valid_to=t.valid_to, note=f"{t.version_label} から改版")
            for it in t.items:
                d = {k: getattr(it, k) for k in it._meta.fields if k not in ("id", "template")}
                TemplateItem.create(template=new, **d)
            t.valid_to = vf - dt.timedelta(days=1)
            t.save()
        log("create", "template", new.id, f"改版 {t.id}→{new.id} 適用{vf}")
        go(f"/templates/{new.id}", f"新しい版を作成しました。旧版は {t.valid_to} までの適用になりました")
    elif f.get("act") == "delete":
        if Case.select().where(Case.template == t).exists():
            go(f"/templates/{tid}", "この版で作成した手続きがあるため削除できません（履歴保持）", "danger")
        log("delete", "template", tid, t.name)
        t.delete_instance(recursive=True)
        go("/templates", "削除しました")
    t.name = f.get("name") or t.name
    t.version_label = f.get("version_label", "")
    t.valid_from = sv.parse_date(f.get("valid_from")) or t.valid_from
    t.valid_to = sv.parse_date(f.get("valid_to"))
    t.note = f.get("note", "")
    t.save()
    log("update", "template", tid, "版情報更新")
    go(f"/templates/{tid}", "保存しました")


@app.route("/templates/<tid:int>/items/new", method=["GET", "POST"])
@app.route("/templates/<tid:int>/items/<iid:int>", method=["GET", "POST"])
@login_required("admin", "hr")
def template_item(tid, iid=None):
    t = get_or_404(ProcTemplate, tid)
    it = get_or_404(TemplateItem, iid) if iid else None
    if it and it.template_id != t.id:
        abort(404, "見つかりません")
    if request.method == "POST":
        f = form()
        if f.get("act") == "delete" and it:
            log("delete", "template_item", iid, it.title)
            it.delete_instance()
            go(f"/templates/{tid}", "項目を削除しました")
        if not f.get("title", "").strip():
            go(request.path, "項目名は必須です", "danger")
        is_self = f.get("handler") == "self"
        is_target = f.get("handler") == "target"
        fa = request.forms
        data = dict(
            title=f["title"].strip(), description=f.get("description", ""), category=f.get("category", "other"),
            handler_dept=None if (is_self or is_target) else fk(Department, f.get("handler")), is_self=is_self,
            handler_target=is_target, cond_designated=bool(f.get("cond_designated")),
            offset_days=as_int(f.get("offset_days")),
            cond_job_types=",".join(fa.getall("cond_job_types")), cond_emp_types=",".join(fa.getall("cond_emp_types")),
            cond_depts=",".join(fa.getall("cond_depts")), required=",".join(fa.getall("required")),
            system=fk(SystemMaster, f.get("system")),
            account_action=f.get("account_action") if f.get("account_action") in ACCOUNT_ACTIONS else "",
            lend_type=fk(LendType, f.get("lend_type")), expand=f.get("expand", "") if f.get("expand") in EXPANDS else "",
            staff_visible=bool(f.get("staff_visible")) or is_self, phase=f.get("phase", ""), sort=as_int(f.get("sort"), 100),
        )
        if it:
            for k, v in data.items():
                setattr(it, k, v)
            it.save()
            log("update", "template_item", it.id, it.title)
        else:
            it = TemplateItem.create(template=t, **data)
            log("create", "template_item", it.id, it.title)
        go(f"/templates/{tid}", "項目を保存しました")
    return render("template_item.html", t=t, it=it, depts=depts(), handler_depts=depts(handler_only=True),
                  jobs=masters_all(JobType), emps=masters_all(EmploymentType),
                  systems=masters_all(SystemMaster), lendtypes=masters_all(LendType))


# ================================================================= マスタ
MASTERS = {
    "department": (Department, "部署", [("name", "名称", "text"), ("code", "コード", "text"),
                                       ("is_handler", "手続きの担当部署", "bool"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "jobtype": (JobType, "職種", [("name", "名称", "text"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "emptype": (EmploymentType, "雇用形態", [("name", "名称", "text"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "system": (SystemMaster, "対象システム", [("name", "名称", "text"), ("category", "分類", "text"),
                                          ("owner_dept", "管理部署", "dept"), ("privileged", "特権・外部接続（警告を強調）", "bool"),
                                          ("note", "備考", "textarea"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "lendtype": (LendType, "貸与物の種別", [("name", "名称", "text"), ("owner_dept", "管理部署", "dept"),
                                         ("needs_number", "管理番号必須", "bool"), ("security", "紛失時のセキュリティリスクあり", "bool"),
                                         ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "doctype": (DocType, "提出書類", [("name", "名称", "text"), ("owner_dept", "確認担当部署", "dept"),
                                     ("job_types", "対象職種（未選択=全員）", "jobs"), ("emp_types", "対象雇用形態（未選択=全員）", "emps"),
                                     ("description", "説明（本人画面に表示）", "textarea"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
}


@app.get("/masters")
@app.get("/masters/<kind>")
@login_required("admin", "hr")
def masters(kind="department"):
    if kind not in MASTERS:
        abort(404)
    model, label, fields = MASTERS[kind]
    rows = list(model.select().order_by(model.sort, model.id))
    edit = fk(model, request.query.get("edit"))
    return render("masters.html", kind=kind, label=label, fields=fields, rows=rows, edit=edit, MASTERS=MASTERS,
                  depts=depts(), jobs=masters_all(JobType), emps=masters_all(EmploymentType),
                  dept_map={d.id: d.name for d in Department.select()})


@app.post("/masters/<kind>")
@login_required("admin", "hr")
def master_save(kind):
    if kind not in MASTERS:
        abort(404)
    model, label, fields = MASTERS[kind]
    f = form()
    obj = fk(model, f.get("id"))
    data = {}
    for name, _, typ in fields:
        if typ == "bool":
            data[name] = bool(f.get(name))
        elif typ == "int":
            data[name] = as_int(f.get(name), 100)
        elif typ == "dept":
            data[name] = fk(Department, f.get(name))
        elif typ in ("jobs", "emps"):
            data[name] = ",".join(request.forms.getall(name))
        else:
            data[name] = f.get(name, "").strip()
    if not data.get("name"):
        go(f"/masters/{kind}", "名称は必須です", "danger")
    dup = model.get_or_none(model.name == data["name"])
    if dup and (not obj or dup.id != obj.id):
        go(f"/masters/{kind}", "同じ名称が既にあります", "danger")
    if obj:
        for k, v in data.items():
            setattr(obj, k, v)
        obj.save()
        log("update", f"master:{kind}", obj.id, obj.name)
    else:
        obj = model.create(**data)
        log("create", f"master:{kind}", obj.id, obj.name)
    go(f"/masters/{kind}", f"{label}「{obj.name}」を保存しました")


# ================================================================= ユーザー
@app.get("/users")
@login_required("admin")
def users():
    rows = list(User.select().order_by(User.role, User.login_id))
    return render("users.html", rows=rows, depts=depts(), edit=fk(User, request.query.get("edit")),
                  staff_all=list(Staff.select().order_by(Staff.staff_no)))


@app.post("/users")
@login_required("admin")
def user_save():
    if DEMO:
        go("/users", "デモモードではユーザーを変更できません", "warning")
    f = form()
    u = fk(User, f.get("id"))
    me_ = current_user()
    lid = f.get("login_id", "").strip()
    if not lid or not f.get("name", "").strip() or f.get("role") not in ROLES:
        go("/users", "ログインID・氏名・役割は必須です", "danger")
    dup = User.get_or_none(User.login_id == lid)
    if dup and (not u or dup.id != u.id):
        go("/users", "そのログインIDは使われています", "danger")
    if f.get("role") in ("handler", "manager") and not fk(Department, f.get("department")):
        go("/users", "担当者・部署責任者は所属部署が必須です", "danger")
    data = dict(login_id=lid, name=f["name"].strip(), role=f["role"], department=fk(Department, f.get("department")),
                staff=fk(Staff, f.get("staff")), active=bool(f.get("active")))
    if u and u.id == me_.id and (data["role"] != "admin" or not data["active"]):
        go("/users", "自分自身の管理者権限は外せません", "danger")
    pw = None
    if u:
        changes = [k for k, v in data.items() if getattr(u, k) != v]
        for k, v in data.items():
            setattr(u, k, v)
        if f.get("reset_pw"):
            pw = auth.random_pw()
            u.pw_hash = auth.hash_pw(pw)
            u.must_change_pw = True
            changes.append("パスワード再発行")
        if f.get("unlock"):
            u.locked_until = None
            u.failed_count = 0
            changes.append("ロック解除")
        u.save()
        log("update", "user", u.id, f"{u.login_id} 変更: {','.join(changes)}")
    else:
        pw = auth.random_pw()
        u = User.create(pw_hash=auth.hash_pw(pw), must_change_pw=True, **data)
        log("create", "user", u.id, f"{u.login_id} {ROLES[u.role]}")
    if pw:
        return render("issued.html", login_id=u.login_id, pw=pw, back="/users", who=u.name)
    go("/users", "保存しました")


# ================================================================= 設定・ログ・バックアップ
SETTING_LABELS = [
    ("hospital_name", "病院名（画面・帳票に表示）", "text"),
    ("due_soon_days", "「期限が近い」とみなす日数", "int"),
    ("transfer_grace_days", "異動日の何日前からの権限変更記録を有効とするか", "int"),
    ("skip_closed_days", "期限が休日なら直前の平日に前倒しする（1=する）", "text"),
    ("closed_weekdays", "休日の曜日（0=月〜6=日、カンマ区切り）", "text"),
    ("holidays", "休日（祝日・年末年始など）YYYY-MM-DD を改行区切り", "textarea"),
    ("session_minutes", "ログインの有効時間（分）", "int"),
    ("lock_threshold", "ロックまでのログイン失敗回数", "int"),
    ("lock_minutes", "ロック時間（分）", "int"),
    ("api_token", "連携API用トークン（空=API無効）", "text"),
]
INT_RANGES = {
    "due_soon_days": (0, 365), "transfer_grace_days": (0, 365), "session_minutes": (5, 7 * 24 * 60),
    "lock_threshold": (1, 100), "lock_minutes": (1, 24 * 60),
}


@app.route("/settings", method=["GET", "POST"])
@login_required("admin")
def settings():
    if request.method == "POST":
        f = form()
        if DEMO:
            go("/settings", "デモモードでは設定を変更できません", "warning")
        if f.get("act") == "gen_token":
            set_setting("api_token", secrets.token_urlsafe(24))
            log("update", "setting", "api_token", "API トークン再生成")
            go("/settings", "APIトークンを生成しました")
        changed = []
        for key, label, typ in SETTING_LABELS:
            v = f.get(key, "").strip() if key != "holidays" else f.get(key, "")
            if typ == "int":
                lo, hi = INT_RANGES.get(key, (0, 100000))
                if not v.lstrip("-").isdigit() or not lo <= int(v) <= hi:
                    go("/settings", f"「{label}」は {lo}〜{hi} の整数で入力してください", "danger")
            if key == "closed_weekdays" and any(x.strip() not in list("0123456")
                                                for x in v.split(",") if x.strip()):
                go("/settings", "休日の曜日は 0〜6 をカンマ区切りで入力してください", "danger")
            if v != get_setting(key):
                set_setting(key, v)
                changed.append(key)
        log("update", "setting", "", ",".join(changed))
        go("/settings", "設定を保存しました")
    vals = {k: get_setting(k) for k, _, _ in SETTING_LABELS}
    return render("settings.html", labels=SETTING_LABELS, vals=vals)


@app.get("/logs")
@login_required("admin", "auditor")
def logs():
    q = request.query.decode()
    lq = AuditLog.select()
    if q.get("user"):
        lq = lq.where(AuditLog.user_name.contains(q.get("user")))
    if q.get("action"):
        lq = lq.where(AuditLog.action == q.get("action"))
    if q.get("target"):
        lq = lq.where(AuditLog.target.contains(q.get("target")))
    d1, d2 = sv.parse_date(q.get("from")), sv.parse_date(q.get("to"))
    if d1:
        lq = lq.where(AuditLog.ts >= dt.datetime.combine(d1, dt.time()))
    if d2:
        lq = lq.where(AuditLog.ts < dt.datetime.combine(d2 + dt.timedelta(days=1), dt.time()))
    lq = lq.order_by(AuditLog.id.desc())
    if q.get("csv"):
        rows = [[l.ts, l.user_name, l.ip, l.action, l.target, l.target_id, l.detail] for l in lq.limit(100000)]
        return csv_response(csvio.to_csv(["日時", "利用者", "IP", "操作", "対象", "対象ID", "詳細"], rows),
                            "操作ログ.csv", "audit_log")
    log("view", "audit_log", "", "")
    actions = [r.action for r in AuditLog.select(AuditLog.action).distinct()]
    return render("logs.html", rows=list(lq.limit(500)), q=q, actions=actions)


@app.route("/backup", method=["GET", "POST"])
@login_required("admin")
def backup_page():
    if request.method == "POST":
        f = form()
        if f.get("act") == "create":
            p = bk.make_backup(DB_PATH, UPLOADS, BACKUPS)
            log("backup", "system", "", os.path.basename(p))
            go("/backup", f"バックアップを作成しました：{os.path.basename(p)}")
        elif f.get("act") == "restore":
            if DEMO:
                go("/backup", "デモモードでは復元できません", "warning")
            up = request.files.get("file")
            if not up or not up.filename.lower().endswith(".zip"):
                go("/backup", "バックアップ zip を選択してください", "danger")
            tmp = os.path.join(BACKUPS, f"_upload_{uuid.uuid4().hex}.zip")
            up.save(tmp)
            try:
                pre = bk.restore(tmp, DB_PATH, UPLOADS, BACKUPS)
            except Exception as e:
                go("/backup", f"復元に失敗しました：{e}", "danger")
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
            log("restore", "system", "", f"復元 {up.filename}（復元前の状態: {os.path.basename(pre) if pre else '-'}）")
            go("/backup", "復元しました。復元前の状態は自動でバックアップ済みです")
    return render("backup.html", files=bk.list_backups(BACKUPS), db_size=os.path.getsize(DB_PATH))


@app.get("/backup/download/<name>")
@login_required("admin")
def backup_download(name):
    if ("/" in name or "\\" in name or ".." in name or not name.startswith("staffgate-backup-")
            or not name.endswith(".zip")):
        abort(400)
    log("export", "backup", "", name)
    return static_file(name, root=BACKUPS, download=name)


# ================================================================= CSV
@app.get("/csv")
@login_required("admin", "hr", "auditor")
def csv_hub():
    return render("csv.html", result=None)


@app.get("/csv/export/<what>")
@login_required("admin", "hr", "auditor")
def csv_export(what):
    t = sv.today()
    if what == "staff":
        return csv_response(csvio.export_staff(Staff.select().order_by(Staff.staff_no)), "職員.csv", "staff")
    if what == "lends":
        rows = [[l.staff.staff_no, l.lend_type.name, l.item_no, l.lent_date, l.returned_date, l.status, l.note]
                for l in Lend.select().join(Staff).order_by(Staff.staff_no)]
        return csv_response(csvio.to_csv(csvio.LEND_HEADER, rows), "貸与物.csv", "lends")
    if what == "accounts":
        rows = [[r.staff.staff_no, r.system.name, r.action, r.account_id, r.privilege, r.action_date, r.note]
                for r in AccountRecord.select().order_by(AccountRecord.action_date, AccountRecord.id)]
        return csv_response(csvio.to_csv(csvio.ACCOUNT_HEADER, rows), "アカウント記録.csv", "accounts")
    if what == "account_inventory":
        # サイバーセキュリティ対策管理（アカウント棚卸し）向け：現時点の有効アカウント
        rows = []
        for s in Staff.select().order_by(Staff.staff_no):
            for r in sv.account_states(s).values():
                rows.append([s.staff_no, s.name, s.status, s.department.name if s.department else "",
                             r.system.name, r.account_id, r.privilege, r.action, r.action_date,
                             "要確認" if (s.status == "退職" and r.action != "停止") else ""])
        return csv_response(csvio.to_csv(["職員番号", "氏名", "在籍状況", "所属", "システム", "アカウントID", "権限",
                                          "最終操作", "最終操作日", "判定"], rows),
                            f"アカウント棚卸し_{t}.csv", "account_inventory")
    if what == "movements":
        # 電話帳・施設基準管理・研修管理・抗体価管理向け：異動情報
        since = sv.parse_date(request.query.get("since")) or (t - dt.timedelta(days=90))
        rows = [_movement_row(c) for c in Case.select().join(Staff)
                .where((Case.event_date >= since) & (Case.status != "取消")).order_by(Case.event_date)]
        return csv_response(csvio.to_csv(MOVEMENT_HEADER, rows), f"異動情報_{since}以降.csv", "movements")
    if what == "cases":
        rows = []
        for c in Case.select().join(Staff).order_by(Case.event_date):
            p = sv.case_progress(c)
            rows.append([c.id, KINDS[c.kind], c.event_date, c.staff.staff_no, c.staff.name, c.status, p["done"], p["total"], p["overdue"]])
        return csv_response(csvio.to_csv(["ID", "種類", "予定日", "職員番号", "氏名", "状態", "完了数", "対象数", "期限超過"], rows),
                            "手続き一覧.csv", "cases")
    if what == "tasks":
        rows = [[x.case.id, KINDS[x.case.kind], x.case.event_date, x.case.staff.staff_no, x.case.staff.name, x.title,
                 "本人" if x.is_self else (x.handler_dept.name if x.handler_dept else ""), x.due_date, x.status,
                 x.done_at, x.done_by.name if x.done_by else "", x.rec_number, x.rec_confirmer]
                for x in Task.select().join(Case).order_by(Case.event_date, Task.due_date)]
        return csv_response(csvio.to_csv(["手続きID", "種類", "予定日", "職員番号", "氏名", "項目", "担当", "期限", "状態",
                                          "完了日時", "完了者", "番号", "確認者"], rows), "タスク一覧.csv", "tasks")
    if what == "docs":
        rows = [[d.staff.staff_no, d.staff.name, d.doc_type.name, d.status, d.submitted_date, d.confirmed_by, d.note]
                for d in DocSubmission.select().join(Staff).order_by(Staff.staff_no)]
        return csv_response(csvio.to_csv(["職員番号", "氏名", "書類", "状態", "提出日", "確認者", "備考"], rows),
                            "提出書類.csv", "docs")
    if what == "template_items":
        rows = []
        dmap = {d.id: d.name for d in Department.select()}
        for it in TemplateItem.select().join(ProcTemplate).order_by(ProcTemplate.kind, ProcTemplate.valid_from, TemplateItem.sort):
            tp = it.template
            rows.append([KINDS[tp.kind], tp.version_label, tp.valid_from, tp.valid_to, it.title,
                         "本人" if it.is_self else dmap.get(it.handler_dept_id, ""), it.offset_days,
                         CATEGORIES.get(it.category, ""), it.required, it.system.name if it.system else "",
                         it.account_action, it.lend_type.name if it.lend_type else "", EXPANDS.get(it.expand, ""),
                         PHASES.get(it.phase, ""), it.description])
        return csv_response(csvio.to_csv(["種類", "版", "適用開始", "適用終了", "項目", "担当", "期限(日)", "分類", "必須記録",
                                          "システム", "アカウント操作", "貸与物", "展開", "本人画面の区分", "説明"], rows),
                            "テンプレート項目.csv", "template_items")
    abort(404)


MOVEMENT_HEADER = ["種類", "予定日", "状態", "職員番号", "氏名", "ふりがな", "職種", "雇用形態",
                   "異動元/現所属", "異動先", "届出上の配置", "手続きID"]


def _movement_row(c):
    s = c.staff
    return [KINDS[c.kind], c.event_date, c.status, s.staff_no, s.name, s.kana,
            s.job_type.name if s.job_type else "", s.emp_type.name if s.emp_type else "",
            (c.from_dept.name if c.from_dept else (s.department.name if s.department else "")),
            c.to_dept.name if c.to_dept else "", s.designated_role, c.id]


@app.post("/csv/import/<what>")
@login_required("admin", "hr")
def csv_import(what):
    if DEMO:
        go("/csv", "デモモードでは取込は無効です", "warning")
    f = form()
    up = request.files.get("file")
    if not up or not up.filename:
        go("/csv", "ファイルを選択してください", "danger")
    raw = up.file.read()
    dry = bool(f.get("dry_run"))
    create = bool(f.get("create_master"))
    try:
        if what == "staff":
            res = csvio.import_staff(raw, create, dry)
        elif what == "lends":
            res = csvio.import_lends(raw, create, dry, current_user())
        elif what == "accounts":
            res = csvio.import_accounts(raw, create, dry, current_user())
        else:
            abort(404)
    except ValueError as e:
        go("/csv", str(e), "danger")
    log("import", what, "", f"{'確認のみ ' if dry else ''}新規{res['created']} 更新{res['updated']} エラー{len(res['errors'])}")
    return render("csv.html", result=res, what=what, dry=dry)


@app.get("/csv/sample/<what>")
@login_required("admin", "hr")
def csv_sample(what):
    samples = {
        "staff": (csvio.STAFF_HEADER, [["10001", "山田 花子", "やまだ はなこ", "3階病棟", "看護師", "常勤", "在籍", "2020-04-01", "", "", ""]]),
        "lends": (csvio.LEND_HEADER, [["10001", "PHS", "PHS-0123", "2020-04-01", "", "貸与中", ""]]),
        "accounts": (csvio.ACCOUNT_HEADER, [["10001", "電子カルテ", "発行", "yamada.h", "看護師", "2020-03-28", ""]]),
    }
    if what not in samples:
        abort(404)
    h, rows = samples[what]
    response.content_type = "text/csv; charset=utf-8"
    response.set_header("Content-Disposition", f"attachment; filename=sample_{what}.csv")
    return csvio.to_csv(h, rows)


# ================================================================= 連携API（読み取り専用）
def _api_auth():
    tok = get_setting("api_token")
    given = request.headers.get("Authorization", "").replace("Bearer ", "").strip()
    if not tok or not given or not secrets.compare_digest(tok, given):
        raise HTTPResponse(json.dumps({"error": "unauthorized"}), status=401,
                           headers={"Content-Type": "application/json"})
    AuditLog.create(user_name="API", ip=auth.client_ip(), action="api", target=request.path,
                    detail=request.query_string)


def _json(obj):
    response.content_type = "application/json; charset=utf-8"
    return json.dumps(obj, ensure_ascii=False, default=str)


@app.get("/api/v1/movements")
def api_movements():
    _api_auth()
    since = sv.parse_date(request.query.get("since")) or (sv.today() - dt.timedelta(days=90))
    rows = [dict(zip(MOVEMENT_HEADER, _movement_row(c))) for c in Case.select().join(Staff)
            .where((Case.event_date >= since) & (Case.status != "取消")).order_by(Case.event_date)]
    return _json({"since": since, "items": rows})


@app.get("/api/v1/accounts")
def api_accounts():
    _api_auth()
    out = []
    for s in Staff.select().order_by(Staff.staff_no):
        for r in sv.account_states(s).values():
            out.append({"staff_no": s.staff_no, "name": s.name, "status": s.status, "system": r.system.name,
                        "account_id": r.account_id, "last_action": r.action, "last_action_date": r.action_date})
    return _json({"items": out, "warnings": len(sv.account_warnings())})


@app.get("/api/v1/health")
def api_health():
    return _json({"status": "ok", "version": VERSION})


@app.error(403)
@app.error(404)
@app.error(400)
@app.error(413)
def _err(e):
    try:
        return render("error.html", code=e.status_code, msg=e.body)
    except Exception:
        return f"{e.status_code} {e.body}"


@app.error(500)
def _err500(e):
    # 内部情報（スタックトレース等）は画面に出さず、サーバのログ（標準エラー）にだけ出す
    import sys
    if getattr(e, "traceback", None):
        print(e.traceback, file=sys.stderr)
    try:
        return render("error.html", code=500, msg="システムエラーが発生しました。管理者に連絡してください。")
    except Exception:
        return "500 Internal Server Error"


setup_done = False


def create_app():
    global setup_done
    if not setup_done:
        setup()
        setup_done = True
    return app
