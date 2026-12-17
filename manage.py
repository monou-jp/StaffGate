#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""StaffGate 管理コマンド

  python manage.py init              初期化（マスタ・テンプレートのサンプルと管理者を作成）
  python manage.py run [--host 127.0.0.1] [--port 8080]
  python manage.py demo              デモデータで作り直す（既存データは消えます）
  python manage.py backup [--keep 30]
  python manage.py restore <zipファイル>
  python manage.py reset-password <ログインID>
  python manage.py version
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from staffgate import __version__, conf  # noqa: E402
from staffgate import app as appmod  # noqa: E402
from staffgate.models import User, Department, Staff  # noqa: E402


def main():
    p = argparse.ArgumentParser(description="StaffGate 管理コマンド")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    r = sub.add_parser("run")
    r.add_argument("--host", default=conf.HOST, help=f"待ち受けアドレス（既定 {conf.HOST}。LAN に公開するなら 0.0.0.0）")
    r.add_argument("--port", type=int, default=conf.PORT)
    d = sub.add_parser("demo")
    d.add_argument("--yes", action="store_true", help="確認なしで実行する")
    b = sub.add_parser("backup")
    b.add_argument("--keep", type=int, default=30)
    rs = sub.add_parser("restore")
    rs.add_argument("zip")
    rp = sub.add_parser("reset-password")
    rp.add_argument("login_id")
    sub.add_parser("version")
    a = p.parse_args()

    if a.cmd == "version":
        print(f"StaffGate {__version__}")
        return
    appmod.setup()
    if a.cmd == "init":
        from staffgate.seed import seed_masters, seed_templates, create_admin
        if Department.select().exists() or User.select().exists():
            print("既にデータがあります。初期化を中止しました。")
            return
        D, S, L = seed_masters()
        seed_templates(D, S, L)
        u, pw = create_admin()
        print("初期化しました（マスタ・テンプレートはサンプルです。病院の運用に合わせて編集してください）")
        print(f"  管理者ログインID: {u.login_id}")
        print(f"  初期パスワード : {pw}   ※初回ログイン時に変更を求められます")
    elif a.cmd == "run":
        app = appmod.create_app()
        try:
            from waitress import serve
            print(f"StaffGate {__version__} を起動します http://{a.host}:{a.port}{conf.URL_PREFIX}/ (waitress)")
            serve(app, host=a.host, port=a.port, threads=conf.THREADS, url_prefix=conf.URL_PREFIX)
        except ImportError:
            print(f"StaffGate を起動します http://{a.host}:{a.port}/ (簡易サーバ。本番は waitress 推奨)")
            app.run(host=a.host, port=a.port, quiet=True)
    elif a.cmd == "demo":
        from staffgate.seed import reset_demo, DEMO_PASSWORD
        if Staff.select().exists() and not a.yes:
            ans = input("既存のデータをすべて削除してデモデータに置き換えます。よろしいですか？ [y/N]: ")
            if ans.strip().lower() not in ("y", "yes"):
                print("中止しました")
                return
        reset_demo(appmod.UPLOADS)
        print(f"デモデータを投入しました。ログインID admin / hr / info / nurse3 / audit / staff1 など、パスワード {DEMO_PASSWORD}")
    elif a.cmd == "backup":
        from staffgate.backup import make_backup
        print(make_backup(appmod.DB_PATH, appmod.UPLOADS, appmod.BACKUPS, keep=a.keep))
    elif a.cmd == "restore":
        from staffgate.backup import restore
        pre = restore(a.zip, appmod.DB_PATH, appmod.UPLOADS, appmod.BACKUPS)
        print(f"復元しました。復元前の状態: {pre}")
    elif a.cmd == "reset-password":
        from staffgate import auth
        u = User.get_or_none(User.login_id == a.login_id)
        if not u:
            print("ユーザーが見つかりません")
            return
        pw = auth.random_pw()
        u.pw_hash = auth.hash_pw(pw)
        u.must_change_pw = True
        u.locked_until = None
        u.failed_count = 0
        u.save()
        print(f"{u.login_id} の仮パスワード: {pw}   ※次回ログイン時に変更を求められます")


if __name__ == "__main__":
    main()
