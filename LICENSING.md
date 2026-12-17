# ライセンスについて（Licensing）

StaffGate は、門王（monou.jp）が著作権を持ち、次の 2 つのライセンスから選んで利用できる **デュアルライセンス** で提供しています。

| | オープンソースライセンス | 商用ライセンス |
|---|---|---|
| ライセンス | [GNU AGPL v3.0 以降（AGPL-3.0-or-later）](LICENSE) | 門王との個別契約による独自ライセンス |
| 費用 | 無償 | 有償 |
| 改変・再配布 | 可能 | 契約の範囲で可能 |
| ソースコード公開義務 | **あり**（下記） | **なし** |
| 保証・サポート | なし（無保証） | 契約内容による |

## AGPL-3.0-or-later で使う場合

AGPL は GPL に「ネットワーク越しの利用」に関する条項（第13条）を加えたライセンスです。主な条件は次のとおりです。

- 利用・複製・改変・再配布は自由にできます（商用目的を含む）
- **再配布する場合**（改変の有無を問わず）は、AGPL のもとで、ソースコードとともに配布する必要があります
- **改変したものを、ネットワーク越しに利用者に使わせる場合**（院内 LAN で職員に使わせる場合も含む）は、
  その利用者に **改変後のソースコード全体を入手できる手段を提供** する必要があります（第13条）
- StaffGate と組み合わせて一体のプログラムとして配布・提供する改変部分・追加部分にも AGPL が適用されます
- 著作権表示・ライセンス表示を削除してはいけません

### よくある利用形態の目安

| 利用形態 | AGPL で利用できるか |
|---|---|
| 病院が StaffGate を **改変せずに** 院内で運用する | ◯ 追加の義務はほぼありません |
| 病院が StaffGate を改変して院内で運用する | ◯ 院内の利用者が改変後のソースを入手できるようにする（`SOURCE_URL` で入手先を表示） |
| ベンダーが導入支援・保守サービスとして病院に設置する（改変なし） | ◯ |
| ベンダーが改変・機能追加して病院に納品する | ◯ 納品先に AGPL でソースを提供する必要があります |
| 改変版を SaaS（クラウドサービス）として複数の病院に提供する | ◯ 利用者（病院の職員）にソースの入手手段を提供する必要があります |
| 改変・追加部分のソースを非公開のまま製品やサービスに組み込みたい | ✕ → **商用ライセンスが必要** |
| AGPL の条件を社内規程・契約上満たせない | ✕ → **商用ライセンスが必要** |

> この表は一般的な目安であり、法的助言ではありません。最終的な判断は [LICENSE](LICENSE) の条文と、必要に応じて専門家の助言に基づいて行ってください。

## 商用ライセンス

AGPL のソースコード公開義務などを満たせない形で StaffGate を利用・改変・組み込み・提供したい場合は、商用ライセンスを提供します。
条件（対象範囲、期間、サポートの有無、費用）は個別にご相談ください。

- 問い合わせ先：門王 <https://monou.jp/>
- 商用ライセンスは StaffGate 本体のコードに適用されます。同梱しているサードパーティのソフトウェア
  （Bootstrap、Bootstrap Icons）および依存ライブラリ（bottle、peewee、Jinja2、waitress）は、それぞれのライセンス
  （[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）に従います。いずれも商用利用・非公開での利用が可能な寛容なライセンスです。

## コントリビューション（貢献）について

デュアルライセンスを維持するため、外部からのコントリビューション（プルリクエスト等）は、
**[コントリビューターライセンス契約（CLA）](CLA.md) に同意いただいたものだけを取り込みます。**
CLA により、コントリビューターは著作権を保持したまま、門王に対して、貢献したコードを AGPL および商用ライセンスを含む
任意の条件で利用・再許諾する権利を許諾します。詳しくは [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

---

## English summary

StaffGate is dual-licensed by 門王 (monou.jp):

1. **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)) — free of charge. If you modify StaffGate and let users
   interact with it over a network, you must offer those users the complete corresponding source code of your modified version (AGPL §13).
2. **Commercial license** — for use cases that cannot comply with the AGPL (e.g. keeping modifications proprietary).
   Contact: <https://monou.jp/>.

Contributions are accepted only under the [Contributor License Agreement](CLA.md), which allows the project to distribute
contributions under both licenses.
