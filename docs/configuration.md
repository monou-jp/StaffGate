# 設定リファレンス

[← README に戻る](../README.md)

StaffGate の設定は 2 種類あります。

| 種類 | 場所 | 主な内容 | 変更の反映 |
|---|---|---|---|
| サーバ設定 | `config.py` または環境変数 | データ保存先、待ち受けアドレス、HTTPS、デモモード | 再起動後 |
| システム設定 | 画面（管理者 → 設定 → システム設定） | 病院名、期限・休日、ログイン有効時間、API トークン | 即時 |

## サーバ設定（config.py ／ 環境変数）

`config.example.py` を `config.py` という名前でコピーして編集します（`config.py` は Git 管理外なので、アップデートで上書きされません）。

```bash
cp config.example.py config.py      # Windows: copy config.example.py config.py
```

同じ項目を **環境変数 `STAFFGATE_<項目名>`** で指定した場合は、環境変数が優先されます。
どちらにも書かなければ既定値が使われます。

| 項目 | 環境変数 | 既定値 | 説明 |
|---|---|---|---|
| `DATA` | `STAFFGATE_DATA` | `./data` | DB・添付写真・バックアップ・セッション署名鍵の保存先。Web 公開ディレクトリの外を推奨 |
| `HOST` | `STAFFGATE_HOST` | `127.0.0.1` | `manage.py run` の待ち受けアドレス。LAN に公開するなら `0.0.0.0` |
| `PORT` | `STAFFGATE_PORT` | `8080` | 待ち受けポート |
| `THREADS` | `STAFFGATE_THREADS` | `8` | waitress のスレッド数 |
| `URL_PREFIX` | `STAFFGATE_URL_PREFIX` | （空） | サブディレクトリで公開する場合の接頭辞（例：`/staffgate`） |
| `TRUST_PROXY` | `STAFFGATE_TRUST_PROXY` | `False` | リバースプロキシの `X-Forwarded-For` / `X-Forwarded-Proto` を信頼する。**プロキシ経由でしか到達できない構成でのみ** `True` |
| `COOKIE_SECURE` | `STAFFGATE_COOKIE_SECURE` | `False` | HTTPS 公開時に `True`。セッション Cookie に Secure 属性を付ける |
| `MAX_BODY` | `STAFFGATE_MAX_BODY` | 20MB | 通常のリクエスト本文の上限（バイト）。添付写真は別途 10MB まで |
| `MAX_RESTORE` | `STAFFGATE_MAX_RESTORE` | 1GB | 画面からのバックアップ復元 zip の上限（バイト） |
| `SOURCE_URL` | `STAFFGATE_SOURCE_URL` | GitHub リポジトリ | 画面フッターの「ソースコード」リンク。改変して運用する場合は改変版の入手先に変更（下記） |
| `DEMO` | `STAFFGATE_DEMO` | `False` | デモモード。**実データの環境では絶対に有効にしない**（定期的に全データが消えます） |
| `DEMO_RESET_HOURS` | `STAFFGATE_DEMO_RESET_HOURS` | `24` | デモモードで全データを作り直す間隔（時間） |
| — | `STAFFGATE_CONFIG` | `./config.py` | 設定ファイルの場所を変える場合に指定 |

真偽値は環境変数では `1` / `true` / `yes` / `on` を真とみなします。

### SOURCE_URL と AGPL について
StaffGate は AGPL-3.0-or-later です。**StaffGate を改変し**、その改変版を院内の職員などネットワーク越しの利用者に使わせる場合、
AGPL 第13条により、利用者が改変版のソースコードを入手できるようにする必要があります。
画面フッターに「ソースコード」リンクを表示しているので、改変した場合は `SOURCE_URL` を改変版の入手先（院内の Git サーバ、
ファイル共有の zip など）に変えてください。改変せずに使う場合は既定値のままで構いません。
詳しくは [LICENSING.md](../LICENSING.md) を参照してください。

## システム設定（画面）

管理者でログインし、「設定 → システム設定」で変更します。

| 項目 | 既定値 | 説明 |
|---|---|---|
| 病院名 | サンプル病院 | 画面・帳票に表示 |
| 「期限が近い」とみなす日数 | 3 | ホーム・担当タスクの「期限が近い」の範囲 |
| 異動日の何日前からの権限変更記録を有効とするか | 14 | 異動の警告判定で、この日数より前の権限変更記録は「対応済み」とみなさない |
| 期限が休日なら直前の平日に前倒しする | 1 | `1` = する、それ以外 = しない |
| 休日の曜日 | 5,6 | 0=月 … 6=日 をカンマ区切り |
| 休日（祝日・年末年始など） | （空） | `YYYY-MM-DD` を改行区切り。祝日はコードに持たないので毎年登録してください |
| ログインの有効時間（分） | 480 | ログインしてからセッションが切れるまでの時間 |
| ロックまでのログイン失敗回数 | 5 | 連続して失敗するとロック |
| ロック時間（分） | 15 | |
| 連携 API 用トークン | （空） | 空なら API は無効。「API トークンを生成」で推測困難な値を作成 |
