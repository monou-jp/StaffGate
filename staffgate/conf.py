# SPDX-License-Identifier: AGPL-3.0-or-later
"""設定の読み込み

優先順位（上ほど優先）:
  1. 環境変数（STAFFGATE_*）
  2. プロジェクト直下の config.py（config.example.py をコピーして作成。Git 管理外）
  3. このファイルの既定値

本番運用で安全な値を既定値にしています（デモモードは既定で無効）。
"""
import importlib.util
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_user_config():
    path = os.environ.get("STAFFGATE_CONFIG") or os.path.join(BASE_DIR, "config.py")
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("staffgate_user_config", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_user = _load_user_config()


def _get(name, default):
    env = os.environ.get("STAFFGATE_" + name)
    if env is not None:
        return env
    if _user is not None and hasattr(_user, name):
        return getattr(_user, name)
    return default


def _bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


# デモモード（ダミーデータ投入・定期リセット・ログイン画面にデモアカウント表示）
# 本番データを入れる環境では絶対に有効にしないでください（定期的に全データが消去されます）
DEMO = _bool(_get("DEMO", False))
DEMO_RESET_HOURS = float(_get("DEMO_RESET_HOURS", 24))

# データ保存先（DB・添付・バックアップ・セッション署名鍵）
DATA_DIR = os.path.abspath(str(_get("DATA", os.path.join(BASE_DIR, "data"))))
DB_PATH = os.path.join(DATA_DIR, "staffgate.db")
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
BACKUPS_DIR = os.path.join(DATA_DIR, "backups")
SECRET_PATH = os.path.join(DATA_DIR, "secret.key")

# manage.py run の既定の待ち受け
HOST = str(_get("HOST", "127.0.0.1"))
PORT = int(_get("PORT", 8080))
THREADS = int(_get("THREADS", 8))
# サブディレクトリで公開する場合の接頭辞（例: "/staffgate"）。manage.py run（waitress）で使用
URL_PREFIX = str(_get("URL_PREFIX", "")).rstrip("/")

# リバースプロキシ配下で X-Forwarded-For / X-Forwarded-Proto を信頼するか
# （プロキシを経由しない構成で有効にすると、操作ログの IP を偽装されます）
TRUST_PROXY = _bool(_get("TRUST_PROXY", False))

# HTTPS で公開している場合 True（Cookie に Secure 属性を必ず付ける）
COOKIE_SECURE = _bool(_get("COOKIE_SECURE", False))

# リクエスト本文の上限（バイト）。添付写真は別途 10MB まで
MAX_BODY = int(_get("MAX_BODY", 20 * 1024 * 1024))
# バックアップ復元 zip の上限（バイト）
MAX_RESTORE = int(_get("MAX_RESTORE", 1024 * 1024 * 1024))

# AGPL 第13条：ネットワーク越しの利用者にソースコードの入手先を示すための URL
# 改変して運用する場合は、改変後のソースコードの入手先に変更してください
SOURCE_URL = str(_get("SOURCE_URL", "https://github.com/monou-jp/StaffGate"))
