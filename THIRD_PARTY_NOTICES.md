# サードパーティソフトウェア（Third-Party Notices）

StaffGate は次のソフトウェアを利用しています。各ソフトウェアの著作権はそれぞれの著作者に帰属し、各ライセンスに従います。
いずれも AGPL-3.0-or-later との組み合わせ、および商用ライセンスでの提供と両立する寛容なライセンスです。

## 同梱しているもの（`static/vendor/`）

| ソフトウェア | バージョン | ライセンス | ライセンス文 |
|---|---|---|---|
| [Bootstrap](https://getbootstrap.com/) | 5.3.3 | MIT | `static/vendor/bootstrap/LICENSE` |
| [Bootstrap Icons](https://icons.getbootstrap.com/) | 1.11.3 | MIT | `static/vendor/bootstrap-icons/LICENSE` |

## 実行時に利用するもの（`requirements.txt`。同梱していません）

| ソフトウェア | ライセンス |
|---|---|
| [Bottle](https://bottlepy.org/) | MIT |
| [peewee](https://github.com/coleifer/peewee) | MIT |
| [Jinja2](https://palletsprojects.com/p/jinja/) | BSD-3-Clause |
| [MarkupSafe](https://palletsprojects.com/p/markupsafe/)（Jinja2 の依存） | BSD-3-Clause |
| [waitress](https://github.com/Pylons/waitress) | ZPL-2.1 |

## 開発時のみ利用するもの（`requirements-dev.txt`）

| ソフトウェア | ライセンス |
|---|---|
| [pytest](https://pytest.org/) | MIT |
