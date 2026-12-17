# 導入ガイド

[← README に戻る](../README.md)

- [1. 動作環境](#1-動作環境)
- [2. 取得とインストール](#2-取得とインストール)
- [3. 初期化](#3-初期化)
- [4. 起動](#4-起動)
- [5. 常駐させる（サービス化）](#5-常駐させるサービス化)
- [6. HTTPS 化（リバースプロキシ）](#6-https-化リバースプロキシ)
- [7. 閉域網（インターネットに出られないサーバ）へのインストール](#7-閉域網インターネットに出られないサーバへのインストール)
- [8. アップデート](#8-アップデート)
- [9. デモモード](#9-デモモード)
- [10. トラブルシューティング](#10-トラブルシューティング)

---

## 1. 動作環境

| 項目 | 要件 |
|---|---|
| Python | 3.10 以上 |
| OS | Windows 10/11・Windows Server、Linux、macOS |
| DB | SQLite（Python 標準。別途インストール不要） |
| ディスク | 本体 約 5MB ＋ データ（添付写真の量による。数百人規模なら数百 MB 程度を目安） |
| ネットワーク | インターネット接続は不要（インストール時のみ pip で取得、または持ち込み） |

## 2. 取得とインストール

```bash
git clone https://github.com/monou-jp/StaffGate.git
cd StaffGate
python -m venv .venv
```

仮想環境を有効にしてから依存ライブラリを入れます。

```bash
# Windows（PowerShell）
.venv\Scripts\Activate.ps1
# Windows（コマンドプロンプト）
.venv\Scripts\activate.bat
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

> Git を使わない場合は、GitHub の「Code → Download ZIP」または Releases から zip を取得して展開してください。

## 3. 初期化

```bash
python manage.py init
```

サンプルのマスタ（部署・職種・雇用形態・システム・貸与物・提出書類）と手続きテンプレート、管理者ユーザー `admin` が作成され、
**管理者の初期パスワードが 1 回だけ表示されます**。控えておいてください（初回ログイン時に変更を求められます）。

> 初期データはすべてサンプルです。運用開始前に [運用ガイド「初期設定」](operation.md#初期設定) の順で病院の運用に合わせてください。

データは既定で `./data/` に保存されます。別の場所（バックアップ対象ドライブなど）にしたい場合は、
`config.py` の `DATA` または環境変数 `STAFFGATE_DATA` で指定してから `init` してください（[設定リファレンス](configuration.md)）。

## 4. 起動

```bash
# 自分の PC だけで試す（既定：127.0.0.1:8080）
python manage.py run

# 院内 LAN の他の PC から使う
python manage.py run --host 0.0.0.0 --port 8080
```

院内の PC から `http://<サーバの IP アドレス>:8080/` を開きます。
`--host 0.0.0.0` で待ち受ける場合は、OS のファイアウォールで院内 LAN からの接続だけを許可してください。

## 5. 常駐させる（サービス化）

### Windows
- **簡単な方法**：`deploy\windows\start.bat` をダブルクリックで起動できます。
  タスクスケジューラで「コンピューターの起動時」「ユーザーがログオンしているかどうかにかかわらず実行する」に設定すると常駐します。
- **サービス化**：[NSSM](https://nssm.cc/) などを使い、`<StaffGate のフォルダ>\.venv\Scripts\python.exe manage.py run --host 0.0.0.0 --port 8080`
  を作業フォルダ `<StaffGate のフォルダ>` でサービス登録します。
- IIS から使う場合は `wsgi.py`（`application`）を WSGI エントリポイントにできます（wfastcgi 等）。

### Linux（systemd）
`deploy/linux/staffgate.service` を参考にしてください。

```bash
sudo useradd --system --home /opt/staffgate staffgate
sudo mkdir -p /var/lib/staffgate && sudo chown staffgate: /var/lib/staffgate
# /opt/staffgate に配置して venv を作成・pip install した後
sudo -u staffgate STAFFGATE_DATA=/var/lib/staffgate /opt/staffgate/.venv/bin/python /opt/staffgate/manage.py init
sudo cp deploy/linux/staffgate.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now staffgate
```

## 6. HTTPS 化（リバースプロキシ）

ログインのパスワードやセッション Cookie を平文で流さないよう、院内 LAN でも HTTPS 化を推奨します。
StaffGate 自体は HTTP で待ち受け、手前のリバースプロキシ（nginx、IIS ARR、Apache など）で HTTPS を終端します。

1. StaffGate は `--host 127.0.0.1` で起動し、プロキシ以外から直接接続できないようにする
2. `config.py`（または環境変数）で次を設定する
   ```python
   TRUST_PROXY = True     # X-Forwarded-For / X-Forwarded-Proto を信頼する
   COOKIE_SECURE = True   # Cookie に Secure 属性を付ける
   ```
3. プロキシ側で `X-Forwarded-For` を **接続元 IP で上書き** し、`X-Forwarded-Proto` を渡す

nginx の例は `deploy/linux/nginx-staffgate.conf` にあります。

> `TRUST_PROXY = True` は、StaffGate にプロキシ経由でしか到達できない構成でだけ有効にしてください。
> 直接アクセスできる状態で有効にすると、操作ログに記録される IP アドレスを偽装されます。

サブディレクトリ（例：`https://intra.example.jp/staffgate/`）で公開する場合は、`URL_PREFIX = "/staffgate"` を設定し、
プロキシは `/staffgate/` 以下をパスを変えずに StaffGate へ転送してください（nginx なら `location /staffgate/ { proxy_pass http://127.0.0.1:8080; }`）。
画面内のリンクには自動的に接頭辞が付きます。

## 7. 閉域網（インターネットに出られないサーバ）へのインストール

インターネットにつながる PC（**サーバと同じ OS・同じ Python のバージョン**）で：

```bash
pip download -r requirements.txt -d wheels
```

`wheels` フォルダと StaffGate 一式をサーバに持ち込み：

```bash
python -m venv .venv
# venv を有効化してから
pip install --no-index --find-links wheels -r requirements.txt
```

依存ライブラリはすべて pure Python のため、通常は OS が違っても動作しますが、同じ環境でダウンロードするのが確実です。

## 8. アップデート

1. **バックアップを取る**：`python manage.py backup`
2. サービスを停止する
3. 新しいバージョンのファイルで置き換える（`git pull`、または zip を展開して上書き。`data/` と `config.py` は残す）
4. `pip install -r requirements.txt` を実行する
5. サービスを起動する

DB の列の追加は起動時に自動で行われます。リリースごとの変更点は [CHANGELOG.md](../CHANGELOG.md) を確認してください。

## 9. デモモード

製品の評価や操作説明用に、架空のデータで動かすモードです。

```bash
# Linux / macOS
STAFFGATE_DEMO=1 python manage.py run
# Windows（PowerShell）
$env:STAFFGATE_DEMO="1"; python manage.py run
```

- 初回起動時に架空の病院・職員約 40 名、入職 4 件・退職 4 件（警告デモ含む）・異動 2 件・休職・復職の手続き、
  アカウント・貸与物・提出書類の記録が作られます
- デモアカウントのパスワードはすべて `demo-pass`：
  `admin`（管理者）/ `hr`（人事）/ `info`（情報システム課）/ `soumu`（総務課）/ `youdo`（施設・用度課）/
  `kansen`（感染対策室）/ `kyouiku`（教育研修室）/ `nurse3`（3 階病棟 師長）/ `audit`（監査）/ `staff1`（入職予定の本人）
- `STAFFGATE_DEMO_RESET_HOURS`（既定 24）時間ごとに全データを作り直します
- デモモードでは CSV 取込・復元・パスワード変更・ユーザー管理・システム設定の変更を無効化しています
- 画面上部に「架空データ」のバナーが表示されます

`python manage.py demo` は、デモモードでなくても現在の DB をデモデータで作り直すコマンドです（既存データは消えます）。

> **注意**：デモデータには共通パスワード `demo-pass` のアカウントが含まれます。デモデータを入れた DB をそのまま本番に使わないでください。
> 本番は空の `data` ディレクトリで `python manage.py init` から始めてください。

インターネットに公開するデモサイトを作る場合は [レンタルサーバ（CGI）への設置](deploy-cgi.md) も参照してください。

## 10. トラブルシューティング

| 症状 | 対処 |
|---|---|
| `ModuleNotFoundError: No module named 'bottle'` など | 仮想環境が有効になっているか確認し、`pip install -r requirements.txt` を実行 |
| 他の PC から接続できない | `--host 0.0.0.0` で起動しているか、OS のファイアウォールでポートを許可しているか確認 |
| `database is locked` | バックアップソフト等が DB ファイルをロックしていないか確認。`data/` をウイルス対策のリアルタイムスキャン対象から除外することも検討 |
| 管理者のパスワードを忘れた | サーバで `python manage.py reset-password admin` |
| ログインが「一時的にロック」される | 管理者がユーザー管理画面で「ロックを解除する」、または `reset-password` |
| 全員が急にログアウトされた | `data/secret.key` が消えると全セッションが無効になります（データへの影響はありません） |
