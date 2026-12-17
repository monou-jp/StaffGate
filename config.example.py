# SPDX-License-Identifier: AGPL-3.0-or-later
"""StaffGate 設定ファイルの例

このファイルを config.py という名前でコピーして編集してください（config.py は Git 管理外です）。
  cp config.example.py config.py        # Linux / macOS
  copy config.example.py config.py      # Windows

同じ項目を環境変数 STAFFGATE_<項目名> で指定した場合は、環境変数が優先されます。
（例: STAFFGATE_DEMO=1, STAFFGATE_DATA=/var/lib/staffgate, STAFFGATE_PORT=8080）
指定しなかった項目は staffgate/conf.py の既定値が使われます。
"""

# ------------------------------------------------------------------ デモモード
# True にすると、ダミーデータを投入し、DEMO_RESET_HOURS ごとに全データを作り直します。
# ログイン画面に共通パスワードのデモアカウントが表示されます。
# ★実データを扱う環境では絶対に True にしないでください★
DEMO = False
DEMO_RESET_HOURS = 24

# ------------------------------------------------------------------ データ保存先
# DB・添付写真・バックアップ・セッション署名鍵を置くディレクトリ。
# 既定はプロジェクト直下の data/。Web 公開ディレクトリの外を推奨します。
# DATA = r"D:\staffgate-data"
# DATA = "/var/lib/staffgate"

# ------------------------------------------------------------------ サーバ（python manage.py run）
# 院内 LAN の他の PC から使う場合は "0.0.0.0"（既定は自分の PC からのみ）
# HOST = "0.0.0.0"
# PORT = 8080
# THREADS = 8
# サブディレクトリで公開する場合（例: https://intra.example.jp/staffgate/）
# URL_PREFIX = "/staffgate"

# ------------------------------------------------------------------ リバースプロキシ・HTTPS
# nginx / IIS ARR / Apache などのリバースプロキシの背後で動かす場合のみ True。
# True にすると X-Forwarded-For（操作ログの IP）と X-Forwarded-Proto を信頼します。
# プロキシを経由せず直接アクセスできる構成で True にすると、IP を偽装されます。
# TRUST_PROXY = False

# HTTPS で公開している場合は True（セッション Cookie に Secure 属性を付けます）
# COOKIE_SECURE = False

# ------------------------------------------------------------------ 上限
# MAX_BODY = 20 * 1024 * 1024          # 通常リクエストの本文上限（バイト）
# MAX_RESTORE = 1024 * 1024 * 1024     # バックアップ復元 zip の上限（バイト）

# ------------------------------------------------------------------ ソースコードの入手先（AGPL 第13条）
# 画面フッターに「ソースコード」リンクとして表示されます。
# StaffGate を改変して院内で運用する場合は、改変後のソースコードを利用者が入手できる
# 場所（院内 Git サーバ等）の URL に変更してください。
# SOURCE_URL = "https://github.com/monou-jp/StaffGate"
