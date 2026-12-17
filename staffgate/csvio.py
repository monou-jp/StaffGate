# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV入出力。Excel で開けるよう UTF-8(BOM付) で出力し、取込は UTF-8 / Shift_JIS(cp932) を自動判定"""
import csv
import io

from .models import (
    db, Department, JobType, EmploymentType, Staff, SystemMaster, LendType,
    AccountRecord, Lend, STAFF_STATUS, ACCOUNT_ACTIONS, LEND_STATUS,
)
from .services import parse_date


def decode_bytes(raw):
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ValueError("文字コードを判定できません（UTF-8 または Shift_JIS で保存してください）")


def _uncell(v):
    # 出力時に付けた数式対策の ' を、取込時には外す（往復しても値が変わらないように）
    if len(v) >= 2 and v[0] == "'" and v[1] in "=+-@":
        return v[1:]
    return v


def read_rows(raw):
    text = decode_bytes(raw)
    rd = csv.DictReader(io.StringIO(text))
    rows = []
    for r in rd:
        rows.append({(k or "").strip(): _uncell((v or "").strip()) for k, v in r.items()})
    return rd.fieldnames or [], rows


_FORMULA_PREFIX = ("=", "+", "-", "@", chr(9), chr(13))  # chr(9)=TAB, chr(13)=CR


def _cell(v):
    """CSV インジェクション対策：Excel が数式と解釈する先頭文字の前に ' を付ける"""
    if v is None:
        return ""
    if isinstance(v, str) and v.startswith(_FORMULA_PREFIX):
        return "'" + v
    return v


def to_csv(header, rows):
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(v) for v in r])
    return buf.getvalue().encode("utf-8")


def _master(model, name, create, errors, line):
    if not name:
        return None
    obj = model.get_or_none(model.name == name)
    if obj is None:
        if create:
            obj = model.create(name=name)
        else:
            errors.append(f"{line}行目: 「{name}」がマスタにありません")
    return obj


# ---------------------------------------------------------------- 職員
STAFF_HEADER = ["職員番号", "氏名", "ふりがな", "所属", "職種", "雇用形態", "在籍状況", "入職日", "退職日", "届出上の配置", "備考"]


def import_staff(raw, create_master, dry_run):
    _, rows = read_rows(raw)
    errors, created, updated = [], 0, 0
    with db.atomic() as tx:
        for i, r in enumerate(rows, start=2):
            no = r.get("職員番号")
            name = r.get("氏名")
            if not no or not name:
                errors.append(f"{i}行目: 職員番号・氏名は必須です")
                continue
            st = r.get("在籍状況") or "在籍"
            if st not in STAFF_STATUS:
                errors.append(f"{i}行目: 在籍状況「{st}」は {'/'.join(STAFF_STATUS)} のいずれか")
                continue
            n_err = len(errors)
            data = dict(
                name=name, kana=r.get("ふりがな", ""),
                department=_master(Department, r.get("所属"), create_master, errors, i),
                job_type=_master(JobType, r.get("職種"), create_master, errors, i),
                emp_type=_master(EmploymentType, r.get("雇用形態"), create_master, errors, i),
                status=st, hire_date=parse_date(r.get("入職日")), retire_date=parse_date(r.get("退職日")),
                designated_role=r.get("届出上の配置", ""), note=r.get("備考", ""),
            )
            if len(errors) > n_err:
                continue
            s = Staff.get_or_none(Staff.staff_no == no)
            if s:
                for k, v in data.items():
                    setattr(s, k, v)
                s.save()
                updated += 1
            else:
                Staff.create(staff_no=no, **data)
                created += 1
        if dry_run:
            tx.rollback()
    return {"created": created, "updated": updated, "errors": errors, "total": len(rows)}


def export_staff(staff_q):
    rows = [[s.staff_no, s.name, s.kana, s.department.name if s.department else "",
             s.job_type.name if s.job_type else "", s.emp_type.name if s.emp_type else "",
             s.status, s.hire_date, s.retire_date, s.designated_role, s.note] for s in staff_q]
    return to_csv(STAFF_HEADER, rows)


# ---------------------------------------------------------------- 貸与物
LEND_HEADER = ["職員番号", "種別", "管理番号", "貸与日", "返却日", "状態", "備考"]


def import_lends(raw, create_master, dry_run, user):
    _, rows = read_rows(raw)
    errors, created = [], 0
    with db.atomic() as tx:
        for i, r in enumerate(rows, start=2):
            s = Staff.get_or_none(Staff.staff_no == r.get("職員番号"))
            if not s:
                errors.append(f"{i}行目: 職員番号「{r.get('職員番号')}」が見つかりません")
                continue
            lt = _master(LendType, r.get("種別"), create_master, errors, i)
            if not lt:
                if not r.get("種別"):
                    errors.append(f"{i}行目: 種別は必須です")
                continue
            ret = parse_date(r.get("返却日"))
            st = r.get("状態") or ("返却済" if ret else "貸与中")
            if st not in LEND_STATUS:
                errors.append(f"{i}行目: 状態「{st}」が不正です")
                continue
            Lend.create(staff=s, lend_type=lt, item_no=r.get("管理番号", ""), lent_date=parse_date(r.get("貸与日")),
                        returned_date=ret, status=st, note=r.get("備考", ""), recorded_by=user)
            created += 1
        if dry_run:
            tx.rollback()
    return {"created": created, "updated": 0, "errors": errors, "total": len(rows)}


# ---------------------------------------------------------------- アカウント
ACCOUNT_HEADER = ["職員番号", "システム", "操作", "アカウントID", "権限", "日付", "備考"]


def import_accounts(raw, create_master, dry_run, user):
    _, rows = read_rows(raw)
    errors, created = [], 0
    with db.atomic() as tx:
        for i, r in enumerate(rows, start=2):
            s = Staff.get_or_none(Staff.staff_no == r.get("職員番号"))
            if not s:
                errors.append(f"{i}行目: 職員番号「{r.get('職員番号')}」が見つかりません")
                continue
            sysm = _master(SystemMaster, r.get("システム"), create_master, errors, i)
            if not sysm:
                continue
            act = r.get("操作") or "発行"
            if act not in ACCOUNT_ACTIONS:
                errors.append(f"{i}行目: 操作「{act}」は {'/'.join(ACCOUNT_ACTIONS)} のいずれか")
                continue
            d = parse_date(r.get("日付"))
            if not d:
                errors.append(f"{i}行目: 日付が不正です")
                continue
            AccountRecord.create(staff=s, system=sysm, action=act, account_id=r.get("アカウントID", ""),
                                 privilege=r.get("権限", ""), action_date=d, note=r.get("備考", ""),
                                 recorded_by=user)
            created += 1
        if dry_run:
            tx.rollback()
    return {"created": created, "updated": 0, "errors": errors, "total": len(rows)}
