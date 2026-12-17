# SPDX-License-Identifier: AGPL-3.0-or-later
"""StaffGate データモデル（peewee + SQLite）

人事情報は「手続きに必要な最小限」に限定している。
給与・評価・住所・生年月日などは意図的に持たない。
"""
import datetime as dt
import json
import os

from peewee import (
    SqliteDatabase, Model, CharField, TextField, IntegerField, BooleanField,
    DateField, DateTimeField, ForeignKeyField,
)

db = SqliteDatabase(None)


def now():
    return dt.datetime.now().replace(microsecond=0)


def init_db(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    db.init(path, pragmas={
        "journal_mode": "wal",
        "foreign_keys": 1,
        "synchronous": 1,
        "busy_timeout": 5000,
    })
    db.connect(reuse_if_open=True)
    db.create_tables(ALL_MODELS, safe=True)
    migrate_columns()
    return db


def migrate_columns():
    """バージョンアップで追加された列を既存DBに追加する（列の追加のみ。削除・型変更はしない）"""
    from playhouse.migrate import SqliteMigrator, migrate
    migrator = SqliteMigrator(db)
    ops = []
    for model in ALL_MODELS:
        table = model._meta.table_name
        existing = {c.name for c in db.get_columns(table)}
        for field in model._meta.sorted_fields:
            if field.column_name not in existing:
                ops.append(migrator.add_column(table, field.column_name, field))
    if ops:
        with db.atomic():
            migrate(*ops)


class Base(Model):
    class Meta:
        database = db


# ---------------------------------------------------------------- マスタ
class Department(Base):
    """部署。職員の所属先にも、タスクの担当部署にもなる"""
    name = CharField(unique=True)
    code = CharField(default="")
    is_handler = BooleanField(default=False)  # 手続きの担当部署として選べるか
    sort = IntegerField(default=100)
    active = BooleanField(default=True)

    class Meta:
        table_name = "department"


class JobType(Base):
    name = CharField(unique=True)
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class EmploymentType(Base):
    name = CharField(unique=True)
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class SystemMaster(Base):
    """アカウントを管理する対象システム（電子カルテ、メール、VPN…）"""
    name = CharField(unique=True)
    category = CharField(default="")
    owner_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    privileged = BooleanField(default=False)  # 特権・リモート系（警告を強調）
    note = TextField(default="")
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class LendType(Base):
    """貸与物の種別（PHS、PC、IDカード、鍵…）"""
    name = CharField(unique=True)
    owner_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    needs_number = BooleanField(default=True)  # 管理番号必須か
    security = BooleanField(default=False)  # 紛失時に情報漏えい・入館リスクがあるもの
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class DocType(Base):
    """提出書類の種別（抗体価、免許証写し…）"""
    name = CharField(unique=True)
    job_types = CharField(default="")  # 対象職種ID（カンマ区切り、空=全員）
    emp_types = CharField(default="")  # 対象雇用形態ID（空=全員）
    owner_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL")  # 確認担当部署
    description = TextField(default="")
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


# ---------------------------------------------------------------- 職員
STAFF_STATUS = ["入職予定", "在籍", "休職", "退職"]


class Staff(Base):
    staff_no = CharField(unique=True)
    name = CharField()
    kana = CharField(default="")
    department = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    job_type = ForeignKeyField(JobType, null=True, on_delete="SET NULL")
    emp_type = ForeignKeyField(EmploymentType, null=True, on_delete="SET NULL")
    status = CharField(default="入職予定")
    hire_date = DateField(null=True)
    retire_date = DateField(null=True)
    # 施設基準の専従・専任や届出に関わる配置（自由記述。施設基準管理システム連携用）
    designated_role = CharField(default="")
    note = TextField(default="")
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)


# ---------------------------------------------------------------- ユーザー
ROLES = {
    "admin": "管理者",
    "hr": "人事・総務",
    "manager": "部署責任者",
    "handler": "担当者",
    "auditor": "監査閲覧",
    "staff": "職員本人",
}


class User(Base):
    login_id = CharField(unique=True)
    name = CharField()
    pw_hash = CharField()
    role = CharField(default="handler")
    department = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    staff = ForeignKeyField(Staff, null=True, on_delete="SET NULL")
    active = BooleanField(default=True)
    must_change_pw = BooleanField(default=False)
    failed_count = IntegerField(default=0)
    locked_until = DateTimeField(null=True)
    last_login = DateTimeField(null=True)
    session_ver = IntegerField(default=0)  # ログアウトで加算し、発行済みセッションを失効させる
    created_at = DateTimeField(default=now)

    @property
    def role_label(self):
        return ROLES.get(self.role, self.role)


# ---------------------------------------------------------------- テンプレート
KINDS = {
    "hire": "入職",
    "retire": "退職",
    "transfer": "異動",
    "leave": "休職",
    "return": "復職",
}
DATE_LABEL = {
    "hire": "入職日",
    "retire": "退職日",
    "transfer": "異動日",
    "leave": "休職開始日",
    "return": "復職日",
}
CATEGORIES = {
    "account": "アカウント",
    "lend": "貸与物",
    "training": "研修",
    "health": "健康管理",
    "document": "書類",
    "facility": "施設・設備",
    "other": "その他",
}
# 展開方式：1件のテンプレート項目から、職員の状態に応じて複数タスクを作る
EXPANDS = {
    "": "なし（1件）",
    "per_account": "有効アカウントごと",
    "per_lend": "貸与中の物品ごと",
}
RECORD_FIELDS = {
    "number": "番号",
    "photo": "写真",
    "confirmer": "確認者",
    "note": "メモ",
}
PHASES = {
    "": "—",
    "before": "初日までに準備",
    "first_day": "初日",
    "first_week": "初週",
}


class ProcTemplate(Base):
    """手続きテンプレート。版（適用期間）を持つ"""
    kind = CharField()
    name = CharField()
    version_label = CharField(default="")
    valid_from = DateField()
    valid_to = DateField(null=True)
    note = TextField(default="")
    created_at = DateTimeField(default=now)

    @property
    def kind_label(self):
        return KINDS.get(self.kind, self.kind)


class TemplateItem(Base):
    template = ForeignKeyField(ProcTemplate, backref="items", on_delete="CASCADE")
    title = CharField()
    description = TextField(default="")
    category = CharField(default="other")
    handler_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    is_self = BooleanField(default=False)  # 職員本人が行う項目
    handler_target = BooleanField(default=False)  # 配属先（異動は異動先）の部署が担当
    offset_days = IntegerField(default=0)  # 予定日からの日数（マイナス=前）
    cond_designated = BooleanField(default=False)  # 届出上の配置（専従・専任等）がある職員のみ
    cond_job_types = CharField(default="")
    cond_emp_types = CharField(default="")
    cond_depts = CharField(default="")  # 配属先（異動は異動先）
    required = CharField(default="")  # number,photo,confirmer,note
    system = ForeignKeyField(SystemMaster, null=True, on_delete="SET NULL")
    account_action = CharField(default="")  # 発行/権限変更/停止
    lend_type = ForeignKeyField(LendType, null=True, on_delete="SET NULL")
    expand = CharField(default="")
    staff_visible = BooleanField(default=False)
    phase = CharField(default="")
    sort = IntegerField(default=100)


# ---------------------------------------------------------------- 貸与物
LEND_STATUS = ["貸与中", "返却済", "紛失", "返却不要"]


class Lend(Base):
    staff = ForeignKeyField(Staff, backref="lends", on_delete="CASCADE")
    lend_type = ForeignKeyField(LendType, on_delete="CASCADE")
    item_no = CharField(default="")
    lent_date = DateField(null=True)
    returned_date = DateField(null=True)
    status = CharField(default="貸与中")
    note = TextField(default="")
    recorded_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    updated_at = DateTimeField(default=now)


class LendReminder(Base):
    lend = ForeignKeyField(Lend, backref="reminders", on_delete="CASCADE")
    remind_date = DateField()
    method = CharField(default="")
    note = TextField(default="")
    recorded_by = ForeignKeyField(User, null=True, on_delete="SET NULL")


# ---------------------------------------------------------------- 手続き
CASE_STATUS = ["進行中", "完了", "取消"]


class Case(Base):
    staff = ForeignKeyField(Staff, backref="cases", on_delete="CASCADE")
    kind = CharField()
    event_date = DateField()
    from_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL", backref="cases_from")
    to_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL", backref="cases_to")
    template = ForeignKeyField(ProcTemplate, null=True, on_delete="SET NULL")
    status = CharField(default="進行中")
    note = TextField(default="")
    created_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    created_at = DateTimeField(default=now)
    closed_at = DateTimeField(null=True)
    closed_by = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="closed_cases")

    @property
    def kind_label(self):
        return KINDS.get(self.kind, self.kind)

    @property
    def date_label(self):
        return DATE_LABEL.get(self.kind, "予定日")

    @property
    def target_dept(self):
        return self.to_dept if self.kind == "transfer" else self.staff.department


TASK_STATUS = ["未着手", "対応中", "完了", "対象外"]


class Task(Base):
    case = ForeignKeyField(Case, backref="tasks", on_delete="CASCADE")
    item = ForeignKeyField(TemplateItem, null=True, on_delete="SET NULL")
    title = CharField()
    description = TextField(default="")
    category = CharField(default="other")
    handler_dept = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    is_self = BooleanField(default=False)
    offset_days = IntegerField(default=0)
    due_date = DateField(null=True)
    due_manual = BooleanField(default=False)  # 手動で期限を変えたら再計算しない
    required = CharField(default="")
    system = ForeignKeyField(SystemMaster, null=True, on_delete="SET NULL")
    account_action = CharField(default="")
    lend_type = ForeignKeyField(LendType, null=True, on_delete="SET NULL")
    lend = ForeignKeyField(Lend, null=True, on_delete="SET NULL")
    staff_visible = BooleanField(default=False)
    phase = CharField(default="")
    sort = IntegerField(default=100)
    status = CharField(default="未着手")
    rec_number = CharField(default="")
    rec_confirmer = CharField(default="")
    rec_note = TextField(default="")
    rec_photo = CharField(default="")
    done_at = DateTimeField(null=True)
    done_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    updated_at = DateTimeField(default=now)

    @property
    def required_list(self):
        return [r for r in self.required.split(",") if r]

    @property
    def is_open(self):
        return self.status in ("未着手", "対応中")


# ---------------------------------------------------------------- アカウント
ACCOUNT_ACTIONS = ["発行", "権限変更", "変更不要確認", "停止"]


class AccountRecord(Base):
    staff = ForeignKeyField(Staff, backref="account_records", on_delete="CASCADE")
    system = ForeignKeyField(SystemMaster, on_delete="CASCADE")
    action = CharField()
    account_id = CharField(default="")
    privilege = CharField(default="")  # 権限・利用者区分
    action_date = DateField()
    note = TextField(default="")
    case = ForeignKeyField(Case, null=True, on_delete="SET NULL")
    task = ForeignKeyField(Task, null=True, on_delete="SET NULL")
    recorded_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    recorded_at = DateTimeField(default=now)


# ---------------------------------------------------------------- 提出書類
DOC_STATUS = ["未提出", "提出済", "確認済", "不要"]


class DocSubmission(Base):
    staff = ForeignKeyField(Staff, backref="docs", on_delete="CASCADE")
    doc_type = ForeignKeyField(DocType, on_delete="CASCADE")
    status = CharField(default="未提出")
    submitted_date = DateField(null=True)
    confirmed_by = CharField(default="")
    note = TextField(default="")
    updated_at = DateTimeField(default=now)

    class Meta:
        indexes = ((("staff", "doc_type"), True),)


# ---------------------------------------------------------------- ログ・設定
class AuditLog(Base):
    ts = DateTimeField(default=now, index=True)
    user = ForeignKeyField(User, null=True, on_delete="SET NULL")
    user_name = CharField(default="")
    ip = CharField(default="")
    action = CharField()  # view / create / update / delete / login / export / ...
    target = CharField(default="")
    target_id = CharField(default="")
    detail = TextField(default="")


class Setting(Base):
    key = CharField(unique=True)
    value = TextField(default="")


ALL_MODELS = [
    Department, JobType, EmploymentType, SystemMaster, LendType, DocType,
    Staff, User, ProcTemplate, TemplateItem, Case, Task, AccountRecord,
    Lend, LendReminder, DocSubmission, AuditLog, Setting,
]

# ---------------------------------------------------------------- 設定
DEFAULT_SETTINGS = {
    "hospital_name": "サンプル病院",
    "due_soon_days": "3",
    "transfer_grace_days": "14",  # 異動日の何日前以降の権限変更記録を有効とみなすか
    "skip_closed_days": "1",  # 期限が休日にあたる場合、直前の平日に前倒し
    "closed_weekdays": "5,6",  # 0=月 … 6=日
    "holidays": "",  # YYYY-MM-DD を改行区切り
    "session_minutes": "480",
    "lock_threshold": "5",
    "lock_minutes": "15",
    "api_token": "",
    "show_staff_tasks_to_manager": "1",
}


def get_setting(key):
    s = Setting.get_or_none(Setting.key == key)
    if s is None:
        return DEFAULT_SETTINGS.get(key, "")
    return s.value


def set_setting(key, value):
    s, _ = Setting.get_or_create(key=key, defaults={"value": value})
    s.value = value
    s.save()


def ids_of(text):
    return [int(x) for x in (text or "").split(",") if x.strip().isdigit()]


def to_json(o):
    return json.dumps(o, ensure_ascii=False, default=str)
