# SPDX-License-Identifier: AGPL-3.0-or-later
"""バックアップと復元

- SQLite のオンラインバックアップ API でDBを整合性を保ったまま複製
- 添付写真（uploads）と一緒に zip 化
- 世代管理（古いものから削除）
"""
import datetime as dt
import os
import shutil
import sqlite3
import tempfile
import zipfile

from .models import db

MAX_EXTRACT = 8 * 1024 * 1024 * 1024  # 展開後の合計サイズ上限（zip 爆弾対策）


def make_backup(db_path, upload_dir, out_dir, keep=30):
    os.makedirs(out_dir, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(out_dir, f"staffgate-backup-{stamp}.zip")
    n = 1
    while os.path.exists(out):
        n += 1
        out = os.path.join(out_dir, f"staffgate-backup-{stamp}-{n}.zip")
    with tempfile.TemporaryDirectory() as tmp:
        snap = os.path.join(tmp, "staffgate.db")
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(snap)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "staffgate.db")
            if os.path.isdir(upload_dir):
                for name in os.listdir(upload_dir):
                    p = os.path.join(upload_dir, name)
                    if os.path.isfile(p):
                        z.write(p, f"uploads/{name}")
    prune(out_dir, keep)
    return out


def prune(out_dir, keep):
    files = sorted(f for f in os.listdir(out_dir) if f.startswith("staffgate-backup-") and f.endswith(".zip"))
    for f in files[:-keep] if keep > 0 else []:
        os.remove(os.path.join(out_dir, f))


def list_backups(out_dir):
    if not os.path.isdir(out_dir):
        return []
    res = []
    for f in sorted(os.listdir(out_dir), reverse=True):
        if f.startswith("staffgate-backup-") and f.endswith(".zip"):
            p = os.path.join(out_dir, f)
            res.append({"name": f, "size": os.path.getsize(p),
                        "mtime": dt.datetime.fromtimestamp(os.path.getmtime(p))})
    return res


def restore(zip_path, db_path, upload_dir, backup_dir):
    """復元前に現状を自動バックアップしてから差し替える"""
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if "staffgate.db" not in names:
            raise ValueError("バックアップファイルに staffgate.db が含まれていません")
        total = 0
        for info in z.infolist():
            n = info.filename
            if n.startswith("/") or "\\" in n or ":" in n or ".." in n.split("/"):
                raise ValueError("不正なパスを含むファイルです")
            if n != "staffgate.db" and not (n.startswith("uploads/") and n.count("/") == 1):
                raise ValueError(f"想定外のファイルが含まれています: {n}")
            total += info.file_size
        if total > MAX_EXTRACT:
            raise ValueError("展開後のサイズが大きすぎます")
        with tempfile.TemporaryDirectory() as tmp:
            z.extractall(tmp)
            snap = os.path.join(tmp, "staffgate.db")
            chk = sqlite3.connect(snap)
            try:
                ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {r[0] for r in chk.execute("select name from sqlite_master where type='table'")}
            finally:
                chk.close()
            if ok != "ok" or "staff" not in tables:
                raise ValueError("DBの整合性チェックに失敗しました")
            pre = make_backup(db_path, upload_dir, backup_dir, keep=0) if os.path.exists(db_path) else None
            # 稼働中DBへ backup API で上書き（接続を開いたままでも安全）
            src = sqlite3.connect(snap)
            dst = sqlite3.connect(db_path)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
            if os.path.isdir(upload_dir):
                shutil.rmtree(upload_dir)
            os.makedirs(upload_dir, exist_ok=True)
            up = os.path.join(tmp, "uploads")
            if os.path.isdir(up):
                for name in os.listdir(up):
                    shutil.copy2(os.path.join(up, name), os.path.join(upload_dir, name))
    try:
        db.close()
        db.connect(reuse_if_open=True)
    except Exception:
        pass
    return pre
