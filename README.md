# StaffGate — 入職・退職・異動 手続き管理システム

[![CI](https://github.com/monou-jp/StaffGate/actions/workflows/ci.yml/badge.svg)](https://github.com/monou-jp/StaffGate/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg)](LICENSE)

職員の **入職・退職・異動・休職・復職** に伴う手続き（アカウント、貸与物、名札、鍵、研修、健康管理など）を、
人事・情報システム・総務・各部署で分担して漏れなく進めるための、医療機関向けの Web システムです。

- **「退職者のアカウントが残っている」** → 退職日・異動日を過ぎても停止／権限変更が記録されていないアカウントを自動で警告
- **「貸与物が返ってこない」** → 退職者（予定含む）の未返却一覧と督促記録
- **「入職初日に PC に入れない」** → 入職日から逆算した期限で各部署にタスクを自動で割り振り、期限超過をアラート
- **「監査で説明できない」** → 誰が・いつ・何をしたかの記録を、そのまま監査・施設基準の確認に使える帳票として出力

Python と SQLite だけで動き、DB サーバも外部インターネット接続も不要です。院内の常時起動 PC 1 台から運用できます。

> 門王（[monou.jp](https://monou.jp/)）の医療機関向け OSS シリーズの一つです。単体で完結して動きます。

---

## まず試す（デモモード・約 3 分）

Python 3.10 以上が必要です。

```bash
git clone https://github.com/monou-jp/StaffGate.git
cd StaffGate
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# デモモードで起動（架空の病院・職員約40名のデータが自動で入ります）
# Linux/macOS:
STAFFGATE_DEMO=1 python manage.py run
# Windows (PowerShell):
$env:STAFFGATE_DEMO="1"; python manage.py run
```

ブラウザで <http://127.0.0.1:8080/> を開き、ログイン画面に表示されるデモアカウント
（例：`hr` / `demo-pass`）でログインしてください。役割ごとに見える画面が変わります。

> デモモードは 24 時間ごとに全データを作り直します。**実データでは使わないでください。**

## 本番導入

```bash
python manage.py init                 # サンプルのマスタ・テンプレートと管理者を作成（初期パスワードを表示）
python manage.py run --host 0.0.0.0   # 院内 LAN に公開して起動
```

詳しくは **[導入ガイド](docs/install.md)** を参照してください（Windows 常駐化、Linux/systemd、
リバースプロキシで HTTPS 化、閉域網でのインストール、レンタルサーバ（CGI）への設置）。

## 主な機能

| 分類 | 内容 |
|---|---|
| 手続きテンプレート | 入職・退職・異動・休職・復職ごとの項目、担当部署、期限（予定日±日数）、対象条件、完了に必要な記録、版（適用期間）管理 |
| 手続きの実行 | 対象者と予定日を登録するとタスクを自動生成して各部署に割り振り。予定日変更で期限を自動再計算、休日は前倒し。部署別進捗マトリクス、チェックシート印刷 |
| アカウント台帳 | 発行／権限変更／変更不要確認／停止の記録。タスク完了で自動記録。退職・異動後の未停止・未変更を警告（特権・外部接続を優先表示） |
| 貸与物台帳 | 貸与・返却・紛失・督促の記録。退職者の未返却一覧 |
| 本人向け画面 | 入職者本人が「初日までに準備すること」等のチェックリストや提出書類の状況を確認 |
| 記録・帳票 | 期間ごとの完了状況、**監査向け：退職者のアカウント停止日・貸与物返却日一覧**、操作ログ（閲覧・出力も記録） |
| 共通 | 役割・部署単位の権限、CSV 入出力（Shift_JIS 自動判定）、読み取り専用 API、バックアップ／復元、スマホ対応 |

機能の詳細は **[機能一覧](docs/features.md)** を参照してください。

## ドキュメント

| ドキュメント | 内容 |
|---|---|
| [導入ガイド](docs/install.md) | インストール、初期化、常駐化、HTTPS、アップデート |
| [設定リファレンス](docs/configuration.md) | `config.py`／環境変数／画面のシステム設定 |
| [レンタルサーバ（CGI）への設置](docs/deploy-cgi.md) | Apache + CGI 環境での設置手順 |
| [運用ガイド](docs/operation.md) | 初期設定の手順、日常の使い方、役割と権限、バックアップと復元 |
| [機能一覧](docs/features.md) | 画面ごとの機能の詳細 |
| [CSV・API 連携](docs/integration.md) | CSV の形式、読み取り専用 API |
| [セキュリティ](docs/security.md) | セキュリティ対策と、導入時に確認すべきこと |
| [設計メモ](docs/design.md) | 設計判断、追加した機能・見送った機能とその理由 |

## 動作環境

- Python 3.10 以上（3.10〜3.13 で CI テスト）
- 依存ライブラリ：bottle / peewee / Jinja2 / waitress（すべて pure Python。C コンパイラ不要）
- DB：SQLite（ファイル 1 つ）
- OS：Windows / Linux / macOS
- ブラウザ：Edge / Chrome / Safari / Firefox の最新版（CSS/JS/フォントは同梱。外部 CDN 不使用）

目安：職員数百〜千人規模、同時利用者数十人程度なら一般的な事務用 PC で十分です。

## ライセンス

StaffGate は **デュアルライセンス** で提供しています。

1. **[GNU Affero General Public License v3.0 以降（AGPL-3.0-or-later）](LICENSE)** — 無償で利用・改変・再配布できます。
   改変したものをネットワーク越しに利用させる場合は、その利用者に改変後のソースコードを提供する義務があります。
2. **商用ライセンス（有償）** — AGPL の条件（ソースコードの公開など）を満たせない形で利用したい場合のための独自ライセンスです。

どちらが必要かの目安や問い合わせ先は **[LICENSING.md](LICENSING.md)** を参照してください。
同梱しているサードパーティのソフトウェアについては [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。

```
StaffGate — 入職・退職・異動 手続き管理システム
Copyright (C) 2026 門王 (monou.jp)

This program is free software: you can redistribute it and/or modify it under the terms of the
GNU Affero General Public License as published by the Free Software Foundation, either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU Affero General Public License for more details.
```

## コントリビューション

不具合報告・改善提案・プルリクエストを歓迎します。**プルリクエストを送る前に [CONTRIBUTING.md](CONTRIBUTING.md) と
[コントリビューターライセンス契約（CLA）](CLA.md) を確認してください。** デュアルライセンスで提供するため、
コードの取り込みには CLA への同意が必要です。

## セキュリティ

脆弱性を見つけた場合は、公開の Issue ではなく [SECURITY.md](SECURITY.md) の手順で報告してください。

## 免責

本ソフトウェアは無保証です（AGPL-3.0 第15条・第16条）。サンプルとして同梱しているマスタ・テンプレートの値は一般的な運用例であり、
法令・通知・施設基準に基づく基準値ではありません。導入する医療機関の規程に合わせて設定してください。

---
門王（monou.jp）— 病院の情報システム管理に約10年携わった経験をもとに、現場の困りごとを解決する OSS を公開しています。
