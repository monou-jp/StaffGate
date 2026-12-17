# SPDX-License-Identifier: AGPL-3.0-or-later
"""初期データ・デモデータ

- seed_masters(): 本番導入時にも使える初期マスタ・テンプレート（すべてサンプル。病院ごとに編集する前提）
- seed_demo(): 公開デモ用のダミー職員・手続き・記録（実在の人物・病院とは無関係）
"""
import datetime as dt
import os
import random
import shutil

from .models import (
    db, ALL_MODELS, Department, JobType, EmploymentType, SystemMaster, LendType, DocType,
    Staff, User, ProcTemplate, TemplateItem, Case, Task, AccountRecord, Lend, LendReminder,
    DocSubmission, set_setting, now,
)
from . import auth, services as sv

DEMO_PASSWORD = "demo-pass"


def _ids(model, names):
    return ",".join(str(model.get(model.name == n).id) for n in names)


def seed_masters():
    D = {}
    for i, (name, handler) in enumerate([
        ("人事課", True), ("総務課", True), ("情報システム課", True), ("施設・用度課", True),
        ("感染対策室", True), ("教育研修室", True), ("看護部", True), ("医療安全管理室", True),
        ("3階病棟", False), ("4階病棟", False), ("外来", False), ("手術室", False), ("薬剤部", False),
        ("放射線科", False), ("臨床検査科", False), ("リハビリテーション科", False), ("医事課", False),
        ("栄養科", False), ("診療部", False),
    ]):
        D[name] = Department.create(name=name, is_handler=handler or name in ("3階病棟", "4階病棟", "外来", "薬剤部", "医事課"),
                                    sort=(i + 1) * 10)
    for i, n in enumerate(["医師", "看護師", "准看護師", "看護補助者", "薬剤師", "診療放射線技師", "臨床検査技師",
                           "理学療法士", "作業療法士", "管理栄養士", "事務職員", "委託業者"]):
        JobType.create(name=n, sort=(i + 1) * 10)
    for i, n in enumerate(["常勤", "非常勤", "派遣", "委託", "実習生"]):
        EmploymentType.create(name=n, sort=(i + 1) * 10)
    S = {}
    for i, (n, cat, dept, priv) in enumerate([
        ("電子カルテ", "基幹", "情報システム課", False),
        ("医事会計システム", "基幹", "情報システム課", False),
        ("放射線部門システム（RIS/PACS）", "部門", "情報システム課", False),
        ("検査部門システム", "部門", "情報システム課", False),
        ("院内メール", "情報基盤", "情報システム課", False),
        ("グループウェア", "情報基盤", "情報システム課", False),
        ("ファイルサーバ", "情報基盤", "情報システム課", False),
        ("VPN（リモートアクセス）", "外部接続", "情報システム課", True),
        ("勤怠管理システム", "人事", "人事課", False),
        ("入退館システム", "設備", "総務課", True),
    ]):
        S[n] = SystemMaster.create(name=n, category=cat, owner_dept=D[dept], privileged=priv, sort=(i + 1) * 10)
    L = {}
    for i, (n, dept, num, sec) in enumerate([
        ("名札", "総務課", False, False), ("IDカード（入館証）", "総務課", True, True),
        ("ロッカー", "総務課", True, False), ("ロッカー鍵", "総務課", True, False),
        ("部署鍵", "施設・用度課", True, True), ("制服", "施設・用度課", False, False),
        ("PHS", "情報システム課", True, False), ("業務用スマートフォン", "情報システム課", True, True),
        ("ノートPC", "情報システム課", True, True), ("駐車許可証", "総務課", True, False),
    ]):
        L[n] = LendType.create(name=n, owner_dept=D[dept], needs_number=num, security=sec, sort=(i + 1) * 10)
    medical = _ids(JobType, ["医師", "看護師", "准看護師", "薬剤師", "診療放射線技師", "臨床検査技師",
                             "理学療法士", "作業療法士", "管理栄養士"])
    for i, (n, dept, jobs, emps, desc) in enumerate([
        ("抗体価検査結果（麻疹・風疹・水痘・ムンプス）", "感染対策室", "", "",
         "過去の検査結果またはワクチン接種記録の写し。不足時は入職後に検査・接種を案内します。"),
        ("B型肝炎抗体価・ワクチン接種記録", "感染対策室", medical, "", "血液・体液に触れる可能性のある職種が対象です。"),
        ("免許証の写し", "人事課", medical, "", "原本確認のうえ写しを保管します。"),
        ("雇入時健康診断結果", "人事課", "", _ids(EmploymentType, ["常勤", "非常勤"]), "3か月以内の結果。入職後の健診でも可。"),
        ("個人情報保護・守秘義務に関する誓約書", "人事課", "", "", "入職初日に提出してください。"),
        ("実習受入れ書類（実習先学校発行）", "教育研修室", "", _ids(EmploymentType, ["実習生"]), "実習開始前に学校経由で提出。"),
    ]):
        DocType.create(name=n, owner_dept=D[dept], job_types=jobs, emp_types=emps, description=desc, sort=(i + 1) * 10)
    return D, S, L


def _item(tpl, title, dept=None, offset=0, **kw):
    sort = kw.pop("sort", None) or (TemplateItem.select().where(TemplateItem.template == tpl).count() + 1) * 10
    return TemplateItem.create(template=tpl, title=title, handler_dept=dept, offset_days=offset, sort=sort, **kw)


def seed_templates(D, S, L):
    J = lambda *ns: _ids(JobType, ns)  # noqa: E731
    E = lambda *ns: _ids(EmploymentType, ns)  # noqa: E731
    staff_emps = E("常勤", "非常勤", "派遣", "実習生")
    regular = E("常勤", "非常勤")

    def hire_items(t, v2=False):
        _item(t, "入職者情報の登録・職員番号の確定", D["人事課"], -21, category="other", required="number",
              description="職員番号を確定し、本システムと人事システムに登録します。")
        _item(t, "名札の作成・貸与", D["総務課"], -5, category="lend", lend_type=L["名札"])
        _item(t, "IDカード（入館証）の発行・入館権限設定", D["総務課"], -3, category="lend", lend_type=L["IDカード（入館証）"],
              required="number", description="入退館システムの権限は配属先に合わせて設定。")
        _item(t, "電子カルテ アカウント発行", D["情報システム課"], -3, category="account", system=S["電子カルテ"],
              account_action="発行", required="number,confirmer", cond_emp_types=staff_emps,
              description="職種・配属先に応じた利用者区分で発行。初期パスワードは本人へ封書で手渡し。")
        _item(t, "院内メール アカウント発行", D["情報システム課"], -3, category="account", system=S["院内メール"],
              account_action="発行", required="number", cond_emp_types=regular)
        _item(t, "グループウェア アカウント発行", D["情報システム課"], -3, category="account", system=S["グループウェア"],
              account_action="発行", required="number", cond_emp_types=regular)
        _item(t, "放射線部門システム アカウント発行", D["情報システム課"], -3, category="account",
              system=S["放射線部門システム（RIS/PACS）"], account_action="発行", required="number",
              cond_job_types=J("診療放射線技師", "医師"))
        _item(t, "検査部門システム アカウント発行", D["情報システム課"], -3, category="account",
              system=S["検査部門システム"], account_action="発行", required="number", cond_job_types=J("臨床検査技師"))
        _item(t, "勤怠管理システム 登録", D["人事課"], -3, category="account", system=S["勤怠管理システム"],
              account_action="発行", required="number", cond_emp_types=E("常勤", "非常勤", "派遣"))
        _item(t, "PHSの貸与", D["情報システム課"], -1, category="lend", lend_type=L["PHS"], required="number",
              cond_job_types=J("医師", "看護師", "准看護師", "薬剤師", "看護補助者"))
        _item(t, "制服の貸与（サイズ確認）", D["施設・用度課"], -5, category="lend", lend_type=L["制服"],
              cond_job_types=J("看護師", "准看護師", "看護補助者", "理学療法士", "作業療法士", "臨床検査技師", "診療放射線技師"))
        _item(t, "ロッカー・ロッカー鍵の割当", D["総務課"], -3, category="lend", lend_type=L["ロッカー"], required="number")
        _item(t, "駐車許可証の発行", D["総務課"], 0, category="lend", lend_type=L["駐車許可証"], cond_emp_types=regular)
        _item(t, "抗体価・ワクチン接種歴の確認", D["感染対策室"], -7, category="health",
              description="提出書類を確認し、不足があれば検査・接種を案内（詳細は抗体価管理システム側で管理）。")
        _item(t, "個人情報保護・守秘義務の誓約書回収", D["人事課"], 0, category="document", required="confirmer")
        _item(t, "配属部署での受入れ準備（指導担当者の決定）", None, -7, category="other", handler_target=True)
        _item(t, "新規採用者オリエンテーション", D["教育研修室"], 1, category="training", cond_emp_types=staff_emps)
        _item(t, "医療安全・感染対策・情報セキュリティ研修（入職時）", D["教育研修室"], 30, category="training",
              required="confirmer", description="受講記録は研修管理システムへ。")
        _item(t, "雇入時健康診断の実施確認", D["人事課"], 30, category="health", cond_emp_types=regular)
        _item(t, "提出書類をそろえて提出する", None, -7, category="document", is_self=True, staff_visible=True,
              phase="before", description="「提出書類」欄の未提出のものを人事課へ。")
        _item(t, "初日の集合時間・場所・持ち物を確認する", None, -1, category="other", is_self=True,
              staff_visible=True, phase="before", description="8:30 本館2階 人事課前（例）。印鑑・筆記用具・上履き。")
        _item(t, "電子カルテに初回ログインし、パスワードを変更する", None, 0, category="account", is_self=True,
              staff_visible=True, phase="first_day")
        if v2:
            _item(t, "多要素認証（MFA）の登録", None, 0, category="account", is_self=True, staff_visible=True,
                  phase="first_day", cond_emp_types=regular,
                  description="リモートアクセス・メールのMFA登録。情報システム課の案内に沿って設定。")
        _item(t, "情報セキュリティ・SNS利用ルールを読む", None, 5, category="training", is_self=True,
              staff_visible=True, phase="first_week")
        _item(t, "避難経路・消火器・防災設備の位置を確認する", None, 5, category="facility", is_self=True,
              staff_visible=True, phase="first_week")

    h1 = ProcTemplate.create(kind="hire", name="入職手続き", version_label="第1版",
                             valid_from=dt.date(2024, 4, 1), valid_to=dt.date(2026, 3, 31),
                             note="サンプル。病院の運用に合わせて項目・担当・期限を編集してください。")
    hire_items(h1)
    h2 = ProcTemplate.create(kind="hire", name="入職手続き", version_label="第2版（MFA追加）",
                             valid_from=dt.date(2026, 4, 1), note="第1版から改版：多要素認証の登録を初日に追加（サンプル）")
    hire_items(h2, v2=True)

    r = ProcTemplate.create(kind="retire", name="退職手続き", version_label="第1版", valid_from=dt.date(2024, 4, 1),
                            note="サンプル。アカウント停止・貸与物返却は職員の現状から自動展開されます。")
    _item(r, "退職届の受理・最終出勤日の確認", D["人事課"], -30, category="document")
    _item(r, "業務・共有データの引継ぎ確認", None, -7, category="other", handler_target=True,
          description="個人フォルダ・メール内の業務データを部署共有へ移すよう指示。")
    _item(r, "施設基準・届出上の配置の後任確認", D["人事課"], -30, category="other", cond_designated=True,
          description="専従・専任等の配置がある職員。後任と届出要否を確認（施設基準管理システムへ連絡）。")
    _item(r, "アカウント停止", None, 0, category="account", expand="per_account", account_action="停止",
          required="confirmer", description="退職日の業務終了後に停止。停止日をそのまま監査記録に使います。")
    _item(r, "貸与物の返却", None, 0, category="lend", expand="per_lend", required="confirmer")
    _item(r, "守秘義務の再確認書の回収", D["人事課"], 0, category="document")
    _item(r, "電話帳・内線表からの削除", D["総務課"], 1, category="other")
    _item(r, "最終出勤日までに貸与物をまとめて返却する", None, -1, category="lend", is_self=True, staff_visible=True,
          phase="before")

    tr = ProcTemplate.create(kind="transfer", name="異動手続き", version_label="第1版", valid_from=dt.date(2024, 4, 1))
    _item(tr, "アカウント権限の見直し", None, 0, category="account", expand="per_account", account_action="権限変更",
          required="confirmer", description="異動先の業務に合わせて権限を変更。変更不要なら「変更不要確認」として記録。")
    _item(tr, "入館権限（IDカード）の変更", D["総務課"], 0, category="facility")
    _item(tr, "旧部署の鍵の返却・新部署の鍵の貸与", D["施設・用度課"], 0, category="lend", lend_type=L["部署鍵"])
    _item(tr, "名札の所属表記の変更", D["総務課"], -3, category="lend")
    _item(tr, "異動先での業務オリエンテーション", None, 3, category="training", handler_target=True)
    _item(tr, "電話帳・内線表の更新", D["総務課"], 0, category="other")
    _item(tr, "施設基準・届出上の配置の変更確認", D["人事課"], -30, category="other", cond_designated=True,
          description="専従・専任等の配置がある職員の異動。届出の変更要否を確認。")

    lv = ProcTemplate.create(kind="leave", name="休職手続き", version_label="第1版", valid_from=dt.date(2024, 4, 1))
    _item(lv, "休職期間・連絡方法の確認", D["人事課"], -7, category="document")
    _item(lv, "アカウント利用停止の要否確認", None, 0, category="account", expand="per_account",
          account_action="変更不要確認", description="長期の場合は停止。VPN等の外部接続は原則停止（病院の規程に従う）。")
    _item(lv, "業務用PC・スマートフォンの一時返却", D["情報システム課"], 0, category="lend")
    _item(lv, "業務の引継ぎ", None, -3, category="other", handler_target=True)

    rt = ProcTemplate.create(kind="return", name="復職手続き", version_label="第1版", valid_from=dt.date(2024, 4, 1))
    _item(rt, "復職面談・勤務条件の確認", D["人事課"], -14, category="other")
    _item(rt, "産業医面談・健康状態の確認", D["人事課"], -7, category="health")
    _item(rt, "停止中アカウントの再開・権限確認", D["情報システム課"], -1, category="account")
    _item(rt, "休職中の変更点（医療安全・感染対策・システム）の説明", D["教育研修室"], 7, category="training")
    _item(rt, "配属部署での受入れ準備", None, -3, category="other", handler_target=True)


def create_admin(login_id="admin", password=None):
    pw = password or auth.random_pw()
    u = User.create(login_id=login_id, name="システム管理者", pw_hash=auth.hash_pw(pw), role="admin",
                    must_change_pw=password is None)
    return u, pw


# ================================================================= デモ
LAST = ["佐藤", "鈴木", "高橋", "田中", "伊藤", "渡辺", "山本", "中村", "小林", "加藤", "吉田", "山田", "佐々木",
        "山口", "松本", "井上", "木村", "林", "清水", "山崎", "森", "池田", "橋本", "阿部", "石川", "前田", "藤田", "岡田"]
FIRST = [("美咲", "みさき"), ("陽菜", "ひな"), ("結衣", "ゆい"), ("大輔", "だいすけ"), ("翔太", "しょうた"),
         ("彩", "あや"), ("健一", "けんいち"), ("由美", "ゆみ"), ("直樹", "なおき"), ("真由美", "まゆみ"),
         ("拓也", "たくや"), ("明美", "あけみ"), ("恵", "めぐみ"), ("亮", "りょう"), ("沙織", "さおり"),
         ("和也", "かずや"), ("裕子", "ゆうこ"), ("聡", "さとし"), ("優子", "ゆうこ"), ("浩二", "こうじ")]
LAST_KANA = {"佐藤": "さとう", "鈴木": "すずき", "高橋": "たかはし", "田中": "たなか", "伊藤": "いとう", "渡辺": "わたなべ",
             "山本": "やまもと", "中村": "なかむら", "小林": "こばやし", "加藤": "かとう", "吉田": "よしだ", "山田": "やまだ",
             "佐々木": "ささき", "山口": "やまぐち", "松本": "まつもと", "井上": "いのうえ", "木村": "きむら", "林": "はやし",
             "清水": "しみず", "山崎": "やまざき", "森": "もり", "池田": "いけだ", "橋本": "はしもと", "阿部": "あべ",
             "石川": "いしかわ", "前田": "まえだ", "藤田": "ふじた", "岡田": "おかだ"}


def seed_demo():
    rnd = random.Random(20261020)
    t = sv.today()
    with db.atomic():
        D, S, L = seed_masters()
        seed_templates(D, S, L)
        set_setting("hospital_name", "デモ記念病院（架空）")
        set_setting("api_token", "demo-api-token")
        J = {j.name: j for j in JobType.select()}
        E = {e.name: e for e in EmploymentType.select()}
        used = set()

        def name():
            while True:
                ln = rnd.choice(LAST)
                fn, fk = rnd.choice(FIRST)
                if (ln, fn) not in used:
                    used.add((ln, fn))
                    return f"{ln} {fn}", f"{LAST_KANA[ln]} {fk}"

        seq = [1000]

        def staff(dept, job, emp="常勤", status="在籍", hire=None, designated=""):
            seq[0] += rnd.randint(1, 7)
            n, k = name()
            return Staff.create(staff_no=str(seq[0]), name=n, kana=k, department=D[dept], job_type=J[job],
                                emp_type=E[emp], status=status, hire_date=hire, designated_role=designated)

        def give_accounts(s, systems, on):
            for sn in systems:
                AccountRecord.create(staff=s, system=S[sn], action="発行",
                                     account_id=f"u{s.staff_no}", privilege=s.job_type.name, action_date=on)

        def give_lends(s, items, on):
            for ln in items:
                no = f"{ln[:3]}-{rnd.randint(100, 999)}" if L[ln].needs_number else ""
                Lend.create(staff=s, lend_type=L[ln], item_no=no, lent_date=on)

        base_sys = ["電子カルテ", "院内メール", "グループウェア", "勤怠管理システム", "入退館システム"]
        base_lend = ["名札", "IDカード（入館証）", "ロッカー", "ロッカー鍵"]
        roster = [
            ("3階病棟", "看護師", 6), ("4階病棟", "看護師", 5), ("外来", "看護師", 3), ("3階病棟", "看護補助者", 2),
            ("薬剤部", "薬剤師", 2), ("放射線科", "診療放射線技師", 2), ("臨床検査科", "臨床検査技師", 2),
            ("リハビリテーション科", "理学療法士", 2), ("医事課", "事務職員", 3), ("診療部", "医師", 3),
            ("情報システム課", "事務職員", 2), ("人事課", "事務職員", 2), ("総務課", "事務職員", 2),
        ]
        current = []
        for dept, job, n in roster:
            for _ in range(n):
                hire = t - dt.timedelta(days=rnd.randint(200, 4000))
                s = staff(dept, job, hire=hire)
                sysl = list(base_sys)
                if job == "診療放射線技師":
                    sysl.append("放射線部門システム（RIS/PACS）")
                if job == "臨床検査技師":
                    sysl.append("検査部門システム")
                if dept in ("情報システム課", "診療部"):
                    sysl.append("VPN（リモートアクセス）")
                give_accounts(s, sysl, hire - dt.timedelta(days=3))
                lends = list(base_lend)
                if job in ("看護師", "医師", "薬剤師", "看護補助者"):
                    lends.append("PHS")
                if job == "医師":
                    lends.append("業務用スマートフォン")
                give_lends(s, lends, hire)
                current.append(s)
        current[0].designated_role = "医療安全管理者（専従）"
        current[0].save()

        # ---- デモユーザー
        def user(login, nm, role, dept=None, st=None):
            return User.create(login_id=login, name=nm, pw_hash=auth.hash_pw(DEMO_PASSWORD), role=role,
                               department=D[dept] if dept else None, staff=st)
        admin = user("admin", "システム管理者", "admin")
        hr = user("hr", "人事課 担当", "hr", "人事課")
        info = user("info", "情報システム課 担当", "handler", "情報システム課")
        user("soumu", "総務課 担当", "handler", "総務課")
        user("youdo", "施設・用度課 担当", "handler", "施設・用度課")
        user("kansen", "感染対策室 担当", "handler", "感染対策室")
        user("kyouiku", "教育研修室 担当", "handler", "教育研修室")
        user("nurse3", "3階病棟 師長", "manager", "3階病棟")
        user("audit", "監査担当（内部監査）", "auditor")

        def case(s, kind, date, to=None, done_ratio=0.0, creator=hr):
            c = Case.create(staff=s, kind=kind, event_date=date, template=sv.pick_template(kind, date),
                            from_dept=s.department if kind == "transfer" else None, to_dept=to, created_by=creator,
                            created_at=now() - dt.timedelta(days=30))
            sv.generate_tasks(c)
            tasks = list(Task.select().where(Task.case == c).order_by(Task.due_date, Task.id))
            k = int(len(tasks) * done_ratio)
            for x in tasks[:k]:
                form = {"rec_number": f"u{s.staff_no}" if "number" in x.required_list or x.system_id else
                        (f"{(x.lend_type.name if x.lend_type else 'NO')[:3]}-{rnd.randint(100, 999)}" if x.lend_type_id else ""),
                        "rec_confirmer": "確認者A" if "confirmer" in x.required_list else "",
                        "action_date": str(min(x.due_date or t, t))}
                hdl = User.get_or_none(User.department == x.handler_dept) or hr
                sv.complete_task(x, hdl, form)
            return c

        # 入職（10日後・看護師、本人ログインあり）
        n1 = staff("3階病棟", "看護師", status="入職予定")
        case(n1, "hire", t + dt.timedelta(days=10), done_ratio=0.25)
        user("staff1", n1.name, "staff", st=n1)
        for d in DocSubmission.select().where(DocSubmission.staff == n1)[:2]:
            d.status = "提出済"
            d.submitted_date = t - dt.timedelta(days=3)
            d.save()
        # 入職（3日後・薬剤師）
        n2 = staff("薬剤部", "薬剤師", status="入職予定")
        case(n2, "hire", t + dt.timedelta(days=3), done_ratio=0.45)
        # 入職済み（5日前・派遣の看護補助者）一部の期限超過
        n3 = staff("4階病棟", "看護補助者", emp="派遣", status="入職予定")
        case(n3, "hire", t - dt.timedelta(days=5), done_ratio=0.6)
        # 実習生（20日後）
        n4 = staff("リハビリテーション科", "理学療法士", emp="実習生", status="入職予定")
        case(n4, "hire", t + dt.timedelta(days=20), done_ratio=0.0)

        # 退職（20日前に退職、VPNとPHSが残っている＝警告デモ）
        r1 = [s for s in current if s.department.name == "診療部"][0]
        cr1 = case(r1, "retire", t - dt.timedelta(days=20), done_ratio=0.0)
        for x in Task.select().where(Task.case == cr1).order_by(Task.id):
            if (x.system_id and x.system.name == "VPN（リモートアクセス）") or (x.lend_id and x.lend.lend_type.name in ("PHS", "業務用スマートフォン")):
                continue
            sv.complete_task(x, info if x.system_id else hr, {"rec_confirmer": "確認者B",
                                                               "action_date": str(cr1.event_date + dt.timedelta(days=rnd.randint(0, 2)))})
        r1.status = "退職"
        r1.retire_date = cr1.event_date
        r1.save()
        lend_ph = Lend.get_or_none((Lend.staff == r1) & (Lend.status == "貸与中"))
        if lend_ph:
            LendReminder.create(lend=lend_ph, remind_date=t - dt.timedelta(days=7), method="電話", note="今週中に郵送で返却予定とのこと",
                                recorded_by=hr)
        # 退職（15日後）
        r2 = [s for s in current if s.department.name == "4階病棟"][1]
        case(r2, "retire", t + dt.timedelta(days=15), done_ratio=0.15)
        # 退職（2か月前・完了済み）
        r3 = [s for s in current if s.department.name == "医事課"][0]
        cr3 = case(r3, "retire", t - dt.timedelta(days=60), done_ratio=1.0)
        sv.close_case(cr3, hr)
        Case.update(closed_at=now() - dt.timedelta(days=55)).where(Case.id == cr3.id).execute()
        # 退職（1年前・過去データ、停止記録のみ）
        r4 = staff("外来", "看護師", status="退職", hire=t - dt.timedelta(days=2000))
        give_accounts(r4, base_sys, r4.hire_date)
        rd = t - dt.timedelta(days=300)
        r4.retire_date = rd
        r4.save()
        for sn in base_sys:
            AccountRecord.create(staff=r4, system=S[sn], action="停止", account_id=f"u{r4.staff_no}",
                                 action_date=rd + dt.timedelta(days=rnd.choice([0, 0, 1, 3])), recorded_by=info)
        give_lends(r4, base_lend, r4.hire_date)
        Lend.update(status="返却済", returned_date=rd).where(Lend.staff == r4).execute()

        # 異動（10日前、権限変更が一部未記録＝警告デモ）
        m1 = [s for s in current if s.department.name == "3階病棟" and s.job_type.name == "看護師"][2]
        cm1 = case(m1, "transfer", t - dt.timedelta(days=10), to=D["手術室"], done_ratio=0.0)
        for x in Task.select().where(Task.case == cm1).order_by(Task.id):
            if x.system_id and x.system.name in ("電子カルテ", "入退館システム"):
                continue
            sv.complete_task(x, info if x.system_id else hr, {"rec_confirmer": "確認者C", "account_action": "変更不要確認" if x.system_id else "",
                                                               "action_date": str(cm1.event_date)})
        # 異動（12日後・専従者の異動）
        m2 = current[0]
        case(m2, "transfer", t + dt.timedelta(days=12), to=D["医療安全管理室"], done_ratio=0.1)
        # 休職（7日後）・復職（25日後）
        lv = [s for s in current if s.department.name == "外来"][0]
        case(lv, "leave", t + dt.timedelta(days=7), done_ratio=0.2)
        rt = [s for s in current if s.department.name == "4階病棟"][2]
        rt.status = "休職"
        rt.save()
        case(rt, "return", t + dt.timedelta(days=25), done_ratio=0.0)

        # 在籍者の提出書類（大半は確認済み）
        for s in current:
            sv.ensure_doc_submissions(s)
        DocSubmission.update(status="確認済", confirmed_by="人事課", submitted_date=t - dt.timedelta(days=400)).where(
            DocSubmission.staff.in_([s.id for s in current])).execute()
    return admin


def reset_demo(upload_dir=None):
    with db.atomic():
        db.drop_tables(ALL_MODELS, safe=True)
        db.create_tables(ALL_MODELS, safe=True)
        seed_demo()
        set_setting("demo_last_reset", now().isoformat())
    if upload_dir and os.path.isdir(upload_dir):
        shutil.rmtree(upload_dir)
        os.makedirs(upload_dir, exist_ok=True)
