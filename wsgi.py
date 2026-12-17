# SPDX-License-Identifier: AGPL-3.0-or-later
"""WSGI エントリポイント（waitress / mod_wsgi / IIS などから使う場合）"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from staffgate.app import create_app  # noqa: E402

application = create_app()
