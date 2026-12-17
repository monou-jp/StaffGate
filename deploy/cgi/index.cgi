#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""StaffGate CGI エントリポイント（Apache + CGI のレンタルサーバ等で使う場合）

設置方法は docs/deploy-cgi.md を参照してください。
このファイルは改行コード LF・パーミッション 755 で設置してください。
"""
import os
import sys

# StaffGate 本体（manage.py がある場所）。
# 本体を Web 公開ディレクトリの外に置く場合（推奨）は、そのパスを指定してください。
#   例: STAFFGATE_HOME = "/home/ユーザー名/staffgate"
STAFFGATE_HOME = os.environ.get("STAFFGATE_HOME", "")

HERE = os.path.dirname(os.path.abspath(__file__))
if not STAFFGATE_HOME:
    STAFFGATE_HOME = HERE
if STAFFGATE_HOME not in sys.path:
    sys.path.insert(0, STAFFGATE_HOME)

import bottle  # noqa: E402
from staffgate.app import create_app  # noqa: E402

app = create_app()


def cgi_app(environ, start_response):
    # mod_rewrite で /staffgate/cases → /staffgate/index.cgi/cases に書き換えている場合、
    # 画面上のリンクに index.cgi が入らないよう SCRIPT_NAME を設置ディレクトリに直す
    script = environ.get("SCRIPT_NAME", "")
    if script.endswith("/index.cgi") and "/index.cgi" not in environ.get("REQUEST_URI", ""):
        environ["SCRIPT_NAME"] = script[: -len("/index.cgi")]
    return app(environ, start_response)


if __name__ == "__main__":
    bottle.run(app=cgi_app, server="cgi", quiet=True)
