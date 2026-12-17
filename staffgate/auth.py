# SPDX-License-Identifier: AGPL-3.0-or-later
"""認証・セッション・CSRF・監査ログ"""
import base64
import datetime as dt
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import quote

from bottle import request, response, redirect, abort

from . import conf
from .models import User, AuditLog, get_setting, now

SECRET = b""
COOKIE = "sg_session"
ITER = 200_000


def load_secret(path):
    global SECRET
    if os.path.exists(path):
        SECRET = open(path, "rb").read().strip()
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        SECRET = secrets.token_hex(32).encode()
        with open(path, "wb") as f:
            f.write(SECRET)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


# ---------------------------------------------------------------- URL
def root():
    """サブディレクトリ設置（例: https://example.jp/staffgate/）のときの URL 接頭辞。ルート設置なら空文字"""
    return request.script_name.rstrip("/")


def url(path):
    return root() + path


# ---------------------------------------------------------------- パスワード
def hash_pw(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITER)
    return f"pbkdf2${ITER}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def check_pw(pw, stored):
    try:
        _, it, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt), int(it))
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


def pw_problem(pw):
    if len(pw) < 10:
        return "パスワードは10文字以上にしてください"
    kinds = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw),
                 any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw)])
    if kinds < 2:
        return "英字・数字・記号のうち2種類以上を含めてください"
    return None


def random_pw():
    return secrets.token_urlsafe(9)


# ---------------------------------------------------------------- セッション（HMAC署名付きCookie）
def _sign(data):
    return hmac.new(SECRET, data.encode(), hashlib.sha256).hexdigest()


def start_session(user):
    exp = int(time.time()) + int(get_setting("session_minutes") or 480) * 60
    nonce = secrets.token_hex(8)
    data = f"{user.id}|{exp}|{nonce}|{_pw_tag(user)}"
    response.set_cookie(COOKIE, f"{data}|{_sign(data)}", httponly=True, samesite="Lax", path="/",
                        secure=is_https())


def is_https():
    if conf.COOKIE_SECURE:
        return True
    if conf.TRUST_PROXY and request.environ.get("HTTP_X_FORWARDED_PROTO", "").lower() == "https":
        return True
    return request.environ.get("wsgi.url_scheme") == "https"


def _pw_tag(user):
    # パスワード変更・無効化・ログアウトでセッションを失効させるためのタグ
    raw = f"{user.pw_hash}|{user.active}|{user.session_ver or 0}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def revoke_sessions(user):
    """このユーザーの発行済みセッションをすべて無効にする（ログアウト時）"""
    User.update(session_ver=User.session_ver + 1).where(User.id == user.id).execute()


def end_session():
    response.delete_cookie(COOKIE, path="/")


def current_user():
    env = request.environ
    if "sg.user" in env:
        return env["sg.user"]
    env["sg.user"] = None
    raw = request.get_cookie(COOKIE)
    if raw and raw.count("|") == 4:
        data, sig = raw.rsplit("|", 1)
        if hmac.compare_digest(_sign(data), sig):
            uid, exp, nonce, tag = data.split("|")
            if uid.isdigit() and exp.isdigit() and int(exp) > time.time():
                u = User.get_or_none(User.id == int(uid))
                if u and u.active and _pw_tag(u) == tag:
                    env["sg.user"] = u
                    env["sg.nonce"] = nonce
    return env["sg.user"]


def csrf_token():
    u = current_user()
    nonce = request.environ.get("sg.nonce", "anon")
    return _sign(f"csrf|{u.id if u else 0}|{nonce}")[:32]


def check_csrf():
    tok = request.forms.get("_csrf") or request.headers.get("X-CSRF-Token")
    if not tok or not hmac.compare_digest(tok, csrf_token()):
        abort(403, "CSRFトークンが不正です。画面を再読み込みしてください。")


def login_required(*roles):
    """ロール制限付きデコレータ。roles 省略時はログインのみ"""
    def deco(fn):
        def wrapper(*a, **kw):
            u = current_user()
            if not u:
                nxt = request.path + ("?" + request.query_string if request.query_string else "")
                redirect(url("/login?next=") + quote(nxt, safe="/"))
            if u.must_change_pw and request.path not in ("/password", "/logout"):
                redirect(url("/password"))
            if roles and u.role not in roles:
                abort(403, "この画面を表示する権限がありません")
            if request.method == "POST":
                check_csrf()
            return fn(*a, **kw)
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


# ---------------------------------------------------------------- 監査ログ
def client_ip():
    env = request.environ
    if conf.TRUST_PROXY:
        # 最も近いプロキシが付けた値（右端）を採用。左側は利用者が偽装できる
        xff = [x.strip() for x in env.get("HTTP_X_FORWARDED_FOR", "").split(",") if x.strip()]
        if xff:
            return xff[-1][:64]
    return env.get("REMOTE_ADDR", "")[:64]


def log(action, target="", target_id="", detail="", user=None):
    u = user or current_user()
    AuditLog.create(
        user=u, user_name=(u.name if u else ""), ip=client_ip(), action=action,
        target=target, target_id=str(target_id or ""), detail=str(detail)[:2000],
    )


_DUMMY_HASH = hash_pw(secrets.token_hex(16))


def try_login(login_id, pw):
    u = User.get_or_none(User.login_id == login_id)
    if not u or not u.active:
        # 存在しない ID でも同じ時間がかかるようにして、ID の有無を推測されにくくする
        check_pw(pw, _DUMMY_HASH)
        log("login_fail", "user", "", f"login_id={login_id[:100]}", user=None)
        return None, "ログインIDまたはパスワードが違います"
    if u.locked_until and u.locked_until > now():
        log("login_locked", "user", u.id, "", user=u)
        return None, "ログイン試行が続いたため一時的にロックしています。時間をおいてください"
    if not check_pw(pw, u.pw_hash):
        u.failed_count += 1
        if u.failed_count >= int(get_setting("lock_threshold") or 5):
            u.locked_until = now() + dt.timedelta(minutes=int(get_setting("lock_minutes") or 15))
            u.failed_count = 0
        u.save()
        log("login_fail", "user", u.id, "", user=u)
        return None, "ログインIDまたはパスワードが違います"
    u.failed_count = 0
    u.locked_until = None
    u.last_login = now()
    u.save()
    log("login", "user", u.id, "", user=u)
    return u, None
