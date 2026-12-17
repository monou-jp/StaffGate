# レンタルサーバ（CGI）への設置

[← README に戻る](../README.md)

Apache + CGI が使えて Python 3.10 以上が動くレンタルサーバに設置できます。主に **公開デモサイト** や小規模な試用を想定しています。

> **実際の職員情報を扱う本番運用には、院内のサーバ（[導入ガイド](install.md)）を推奨します。**
> CGI はリクエストのたびに Python を起動するため遅く、インターネット上のサーバに人事情報を置くことは
> 医療情報システムの安全管理に関するガイドラインや院内規程との整合を確認する必要があります。

## 準備

- サーバの Python のバージョンを確認（`python3 --version` が 3.10 以上）
- 依存ライブラリをサーバに入れる（SSH が使える場合）
  ```bash
  python3 -m pip install --user -r requirements.txt
  ```
  SSH が使えない場合は、手元で `pip install --target lib -r requirements.txt` を実行し、
  できた `lib` フォルダを StaffGate 本体と一緒にアップロードして、`index.cgi` の `sys.path` に追加してください。

## 設置方法 A：本体を公開ディレクトリの外に置く（推奨）

```
/home/ユーザー/
├── staffgate/              ← StaffGate 本体（manage.py, staffgate/, templates/, static/ …）と data/
└── public_html/
    └── staffgate/          ← 公開ディレクトリ（https://example.jp/staffgate/）
        ├── index.cgi       ← deploy/cgi/index.cgi をコピー
        ├── .htaccess       ← deploy/cgi/.htaccess をコピー
        └── static/         ← 本体の static/ をコピー（またはシンボリックリンク）
```

1. 本体を `~/staffgate` にアップロードする
2. `deploy/cgi/index.cgi` と `deploy/cgi/.htaccess` を公開ディレクトリにコピーする
3. 本体の `static/` を公開ディレクトリにコピーする（CSS/JS を Apache が直接返すため）
4. `index.cgi` の `STAFFGATE_HOME` を本体のパスに書き換える
   ```python
   STAFFGATE_HOME = "/home/ユーザー/staffgate"
   ```
5. 下記「共通の手順」へ

## 設置方法 B：本体ごと公開ディレクトリに置く

公開ディレクトリの外にファイルを置けないサーバの場合です。

1. 本体一式を公開ディレクトリ（例：`public_html/staffgate/`）にアップロードする
2. `deploy/cgi/index.cgi` と `deploy/cgi/.htaccess` を **本体の直下（manage.py と同じ場所）** にコピーする
3. 下記「共通の手順」へ

同梱の `.htaccess` は `data/`・`staffgate/`・`templates/` などへの直接アクセスと、`.py` / `.db` / `.key` などの
ファイルへのアクセスを拒否します。また、起動時に `data/.htaccess`（すべて拒否）を自動で作成します。
**設置後、必ず下記「動作確認」で `data/` が見えないことを確認してください。**

## 共通の手順

1. **改行コードとパーミッション**
   - `index.cgi` は改行コード **LF** で保存（CRLF だと 500 エラーになります。Git で取得した場合は LF になっています）
   - `index.cgi` のパーミッションを `755`
   - `data/`（方法 A では `~/staffgate/data/`）は CGI の実行ユーザーが書き込めるように（多くのサーバでは `755` で可。不可なら `707` 等、サーバの案内に従う）
2. **`.htaccess` の RewriteBase**：サブディレクトリに置いた場合は合わせる
   ```apache
   RewriteBase /staffgate/
   ```
3. **設定**：本体直下に `config.py` を作成（`config.example.py` をコピー）
   - デモサイトにする場合：`DEMO = True`
   - HTTPS で公開する場合：`COOKIE_SECURE = True`
4. **初期化**（デモでない場合）：SSH で `python3 manage.py init` を実行して管理者の初期パスワードを控える。
   SSH が使えない場合は、手元で `init` した `data/` をアップロードしてください

## 動作確認

- `https://example.jp/staffgate/` でログイン画面が表示される
- 次の URL が **403 または 404 になる**（表示・ダウンロードできてしまう場合は設置を見直してください）
  - `https://example.jp/staffgate/data/staffgate.db`
  - `https://example.jp/staffgate/data/secret.key`
  - `https://example.jp/staffgate/config.py`
  - `https://example.jp/staffgate/staffgate/app.py`

## うまく動かないとき

| 症状 | 確認すること |
|---|---|
| 500 Internal Server Error | `index.cgi` の改行コード（LF）、パーミッション（755）、1 行目の `#!/usr/bin/env python3` がサーバの Python を指しているか |
| 画面は出るが CSS が効かない | 方法 A で `static/` をコピーしたか、`.htaccess` の RewriteBase |
| `ModuleNotFoundError` | 依存ライブラリがサーバの Python に入っているか、方法 A の `STAFFGATE_HOME` |
| 保存すると 500 エラー | `data/` に CGI 実行ユーザーの書き込み権限があるか |
