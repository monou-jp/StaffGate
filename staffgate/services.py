# SPDX-License-Identifier: AGPL-3.0-or-later
"""業務ロジック：タスク生成・期限計算・アカウント警告・権限スコープ"""
import datetime as dt

from .models import (
    db, Staff, ProcTemplate, TemplateItem, Case, Task, AccountRecord,
    Lend, DocType, DocSubmission, SystemMaster, ACCOUNT_ACTIONS, LEND_STATUS, get_setting, ids_of, now,
)


def today():
    return dt.date.today()


def parse_date(s):
    if not s:
        return None
    if isinstance(s, dt.date):
        return s
    s = str(s).strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- 期限計算
def _closed_days():
    wd = set(ids_of(get_setting("closed_weekdays")))
    hol = {parse_date(x) for x in get_setting("holidays").splitlines() if parse_date(x)}
    return wd, hol


def calc_due(base, offset, closed=None):
    """予定日 + offset 日。休日にあたれば直前の平日に前倒し（設定で無効化可）"""
    if base is None:
        return None
    d = base + dt.timedelta(days=offset or 0)
    if get_setting("skip_closed_days") != "1":
        return d
    wd, hol = closed or _closed_days()
    for _ in range(31):
        if d.weekday() in wd or d in hol:
            d -= dt.timedelta(days=1)
        else:
            break
    return d


def recalc_case(case):
    """予定日変更時：未完了かつ手動変更していないタスクの期限を再計算"""
    closed = _closed_days()
    n = 0
    for t in case.tasks:
        if t.is_open and not t.due_manual:
            new = calc_due(case.event_date, t.offset_days, closed)
            if new != t.due_date:
                t.due_date = new
                t.save()
                n += 1
    return n


# ---------------------------------------------------------------- アカウント状態
def account_states(staff):
    """システムごとの最新記録を返す {system_id: AccountRecord}"""
    latest = {}
    q = (AccountRecord.select().where(AccountRecord.staff == staff)
         .order_by(AccountRecord.action_date, AccountRecord.id))
    for r in q:
        latest[r.system_id] = r
    return latest


def active_accounts(staff):
    """停止されていないアカウント（最新記録が停止以外）"""
    return [r for r in account_states(staff).values() if r.action != "停止"]


def account_warnings():
    """退職・異動後に停止／権限変更が記録されていないアカウント"""
    t = today()
    grace = int(get_setting("transfer_grace_days") or 14)
    out = []
    # 退職
    retire_dates = {}
    for c in Case.select().where((Case.kind == "retire") & (Case.status != "取消")):
        retire_dates[c.staff_id] = c.event_date
    for s in Staff.select().where(Staff.status == "退職"):
        if s.retire_date and s.id not in retire_dates:
            retire_dates[s.id] = s.retire_date
    for sid, rdate in retire_dates.items():
        if rdate is None or rdate >= t:
            continue
        s = Staff.get_by_id(sid)
        for r in active_accounts(s):
            out.append({
                "type": "退職", "staff": s, "system": r.system, "record": r,
                "base_date": rdate, "days": (t - rdate).days,
            })
    # 異動
    q = Case.select().where((Case.kind == "transfer") & (Case.status != "取消") & (Case.event_date < t))
    for c in q:
        limit = c.event_date - dt.timedelta(days=grace)
        recs = list(AccountRecord.select().where(AccountRecord.staff == c.staff)
                    .order_by(AccountRecord.action_date, AccountRecord.id))
        systems = {}
        for r in recs:
            if r.action_date <= c.event_date:
                systems[r.system_id] = r
        for sys_id, r in systems.items():
            if r.action == "停止":
                continue
            handled = any(x.system_id == sys_id and x.action_date >= limit
                          and x.action in ("権限変更", "変更不要確認", "停止") for x in recs)
            if not handled:
                out.append({
                    "type": "異動", "staff": c.staff, "system": r.system, "record": r,
                    "base_date": c.event_date, "days": (t - c.event_date).days, "case": c,
                })
    out.sort(key=lambda w: (-int(w["system"].privileged), -w["days"]))
    return out


def unreturned_lends(retired_only=False):
    q = (Lend.select(Lend, Staff).join(Staff)
         .where(Lend.status == "貸与中").order_by(Staff.staff_no))
    rows = list(q)
    if retired_only:
        t = today()
        res = []
        for l in rows:
            rc = (Case.select().where((Case.staff == l.staff) & (Case.kind == "retire") & (Case.status != "取消"))
                  .order_by(Case.event_date.desc()).first())
            rdate = rc.event_date if rc else l.staff.retire_date
            if l.staff.status == "退職" or (rdate and rdate <= t + dt.timedelta(days=14)):
                l.retire_on = rdate
                res.append(l)
        return res
    return rows


# ---------------------------------------------------------------- テンプレート選択・タスク生成
def pick_template(kind, date):
    q = (ProcTemplate.select()
         .where((ProcTemplate.kind == kind) & (ProcTemplate.valid_from <= date) &
                ((ProcTemplate.valid_to.is_null()) | (ProcTemplate.valid_to >= date)))
         .order_by(ProcTemplate.valid_from.desc()))
    return q.first()


def item_applies(item, staff, target_dept):
    jt = ids_of(item.cond_job_types)
    et = ids_of(item.cond_emp_types)
    dp = ids_of(item.cond_depts)
    if jt and staff.job_type_id not in jt:
        return False
    if et and staff.emp_type_id not in et:
        return False
    if dp and (target_dept.id if target_dept else None) not in dp:
        return False
    if item.cond_designated and not (staff.designated_role or "").strip():
        return False
    return True


def _new_task(case, item, closed, target=None, **over):
    data = dict(
        case=case, item=item, title=item.title, description=item.description,
        category=item.category, handler_dept=target if item.handler_target else item.handler_dept,
        is_self=item.is_self,
        offset_days=item.offset_days, required=item.required, system=item.system,
        account_action=item.account_action, lend_type=item.lend_type,
        staff_visible=item.staff_visible or item.is_self, phase=item.phase, sort=item.sort,
    )
    data.update(over)
    if data["handler_dept"] is None and not data["is_self"]:
        if data.get("system") is not None:
            data["handler_dept"] = data["system"].owner_dept
        elif data.get("lend_type") is not None:
            data["handler_dept"] = data["lend_type"].owner_dept
    data["due_date"] = calc_due(case.event_date, data["offset_days"], closed)
    return Task.create(**data)


def generate_tasks(case):
    tpl = case.template or pick_template(case.kind, case.event_date)
    if tpl is None:
        return 0
    if case.template_id is None:
        case.template = tpl
        case.save()
    staff = case.staff
    target = case.to_dept if case.kind == "transfer" else staff.department
    closed = _closed_days()
    n = 0
    items = TemplateItem.select().where(TemplateItem.template == tpl).order_by(TemplateItem.sort, TemplateItem.id)
    for it in items:
        if not item_applies(it, staff, target):
            continue
        if it.expand == "per_account":
            for r in active_accounts(staff):
                _new_task(case, it, closed, target, title=f"{it.title}：{r.system.name}", system=r.system,
                          handler_dept=it.handler_dept or r.system.owner_dept, lend_type=None)
                n += 1
        elif it.expand == "per_lend":
            for l in Lend.select().where((Lend.staff == staff) & (Lend.status == "貸与中")):
                label = f"{l.lend_type.name}" + (f"（{l.item_no}）" if l.item_no else "")
                _new_task(case, it, closed, target, title=f"{it.title}：{label}", lend=l, lend_type=l.lend_type,
                          handler_dept=it.handler_dept or l.lend_type.owner_dept)
                n += 1
        else:
            _new_task(case, it, closed, target)
            n += 1
    if case.kind == "hire":
        ensure_doc_submissions(staff)
    return n


def ensure_doc_submissions(staff):
    for d in DocType.select().where(DocType.active == True):  # noqa: E712
        jt, et = ids_of(d.job_types), ids_of(d.emp_types)
        if jt and staff.job_type_id not in jt:
            continue
        if et and staff.emp_type_id not in et:
            continue
        DocSubmission.get_or_create(staff=staff, doc_type=d)


def case_progress(case):
    tasks = list(case.tasks)
    total = len([t for t in tasks if t.status != "対象外"])
    done = len([t for t in tasks if t.status == "完了"])
    t = today()
    overdue = len([x for x in tasks if x.is_open and x.due_date and x.due_date < t])
    by_dept = {}
    for x in tasks:
        key = "本人" if x.is_self else (x.handler_dept.name if x.handler_dept else "未設定")
        d = by_dept.setdefault(key, {"total": 0, "done": 0, "overdue": 0, "na": 0})
        if x.status == "対象外":
            d["na"] += 1
            continue
        d["total"] += 1
        if x.status == "完了":
            d["done"] += 1
        elif x.due_date and x.due_date < t:
            d["overdue"] += 1
    return {
        "total": total, "done": done, "overdue": overdue,
        "pct": int(done * 100 / total) if total else 100,
        "open": len([x for x in tasks if x.is_open]),
        "by_dept": by_dept,
    }


def close_case(case, user):
    """完了確認：職員情報へ反映"""
    s = case.staff
    if case.kind == "hire":
        s.status = "在籍"
        s.hire_date = case.event_date
    elif case.kind == "retire":
        s.status = "退職"
        s.retire_date = case.event_date
    elif case.kind == "transfer":
        if case.to_dept_id:
            s.department = case.to_dept
    elif case.kind == "leave":
        s.status = "休職"
    elif case.kind == "return":
        s.status = "在籍"
    s.updated_at = now()
    s.save()
    case.status = "完了"
    case.closed_at = now()
    case.closed_by = user
    case.save()


def complete_task(task, user, form):
    """タスク完了。アカウント・貸与物の項目は台帳にも記録する"""
    with db.atomic():
        task.rec_number = form.get("rec_number", "").strip()
        task.rec_confirmer = form.get("rec_confirmer", "").strip()
        task.rec_note = form.get("rec_note", "").strip()
        if form.get("rec_photo"):
            task.rec_photo = form["rec_photo"]
        act_date = parse_date(form.get("action_date")) or today()
        staff = task.case.staff
        action = form.get("account_action") if form.get("account_action") in ACCOUNT_ACTIONS else task.account_action
        if task.system_id and action:
            AccountRecord.create(
                staff=staff, system=task.system, action=action,
                account_id=task.rec_number or _last_account_id(staff, task.system),
                privilege=form.get("privilege", "").strip(), action_date=act_date,
                note=task.rec_note, case=task.case, task=task, recorded_by=user,
            )
        if task.lend_id:
            l = task.lend
            result = form.get("lend_result") or "返却済"
            if result not in LEND_STATUS or result == "貸与中":
                result = "返却済"
            l.status = result
            if result == "返却済":
                l.returned_date = act_date
            l.note = (l.note + "\n" if l.note else "") + f"{act_date} {result}（手続きタスク）"
            l.recorded_by = user
            l.updated_at = now()
            l.save()
        elif task.lend_type_id and task.case.kind in ("hire", "transfer", "return"):
            Lend.create(staff=staff, lend_type=task.lend_type, item_no=task.rec_number,
                        lent_date=act_date, recorded_by=user, note=task.rec_note)
        task.status = "完了"
        task.done_at = now()
        task.done_by = user
        task.updated_at = now()
        task.save()


def _last_account_id(staff, system):
    r = (AccountRecord.select().where((AccountRecord.staff == staff) & (AccountRecord.system == system)
                                      & (AccountRecord.account_id != ""))
         .order_by(AccountRecord.action_date.desc(), AccountRecord.id.desc()).first())
    return r.account_id if r else ""


def missing_required(task, form, has_photo):
    miss = []
    for r in task.required_list:
        if r == "photo":
            if not (has_photo or task.rec_photo):
                miss.append("写真")
        elif r == "number" and not form.get("rec_number", "").strip():
            miss.append("番号")
        elif r == "confirmer" and not form.get("rec_confirmer", "").strip():
            miss.append("確認者")
        elif r == "note" and not form.get("rec_note", "").strip():
            miss.append("メモ")
    return miss


# ---------------------------------------------------------------- 権限スコープ
FULL_READ = ("admin", "hr", "auditor")
WRITE_ALL = ("admin", "hr")


def visible_cases(user):
    q = Case.select(Case, Staff).join(Staff)
    if user.role in FULL_READ:
        return q
    if user.role == "staff":
        return q.where(Case.staff == user.staff_id)
    dept = user.department_id
    task_cases = Task.select(Task.case).where(Task.handler_dept == dept)
    cond = Case.id.in_(task_cases)
    if user.role == "manager":
        cond = cond | (Staff.department == dept) | (Case.to_dept == dept) | (Case.from_dept == dept)
    return q.where(cond)


def can_view_case(user, case):
    return visible_cases(user).where(Case.id == case.id).exists()


def can_edit_task(user, task):
    if user.role in WRITE_ALL:
        return True
    if user.role == "staff":
        return task.is_self and task.case.staff_id == user.staff_id
    if user.role in ("handler", "manager"):
        return task.handler_dept_id is not None and task.handler_dept_id == user.department_id
    return False


def visible_staff(user):
    q = Staff.select()
    if user.role in FULL_READ:
        return q
    if user.role == "manager":
        return q.where((Staff.department == user.department_id) |
                       (Staff.id.in_(visible_cases(user).select(Case.staff))))
    if user.role == "handler":
        return q.where(Staff.id.in_(visible_cases(user).select(Case.staff)))
    return q.where(Staff.id == user.staff_id)


def can_edit_system(user, system):
    if user.role in WRITE_ALL:
        return True
    return user.role in ("handler", "manager") and system.owner_dept_id == user.department_id


def editable_systems(user):
    q = SystemMaster.select().where(SystemMaster.active == True).order_by(SystemMaster.sort, SystemMaster.id)  # noqa
    if user.role in WRITE_ALL:
        return list(q)
    return [s for s in q if s.owner_dept_id == user.department_id]


def can_edit_lendtype(user, lt):
    if user.role in WRITE_ALL:
        return True
    return user.role in ("handler", "manager") and lt.owner_dept_id == user.department_id
