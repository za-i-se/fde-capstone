# ADR 0045: Dispute には、顧客の fraud case が確かめたことを出す。毎回、case から読む

[English](../../adr/0045-a-dispute-shows-what-the-customers-fraud-case-found-read-from-the-case.md)

- 状態: Accepted（2026-12-17）
- 要件: AGT-02、DSP-02、DSP-06、UI-03、NFR-09（RBAC）

## 背景

Case を fraud として閉じると、不正の側が dispute のエージェントに知らせ、エージェントが顧客の dispute に記録を付けます（[ADR 0039](0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.ja.md)）。このメッセージが届くのは、閉じた瞬間に開いている dispute だけです。chargeback は、顧客の case を閉じたあとに届くことがよくあります。その dispute には、何も付きませんでした。証拠の一式には、顧客の case の番号はありましたが、case が何を確かめたかは入っていませんでした。

ローカルのデータ（開いている dispute 1,050 件、2026-12-17）では、メッセージからの記録が付いている dispute は 3 件です。case から読むと、顧客の case が fraud として閉じられているものが 235 件、誤検知として閉じられているものが 40 件、まだ開いているものが 426 件、顧客に case がないものが 349 件です。

## 検討した案

| 案 | 判断 |
|---|---|
| 逆向きの 2 つめのメッセージ: dispute が届いたときに、dispute の側が不正の側に尋ねる | 2 つの側が別のシステムなら、これが正しい形。ただし、いまは同じデータベースにある事実のために、壊れうる部品が増える。設計のみ |
| Dispute を取り込むときに、case の結果を dispute に写す | 写しは古くなる: あとで開いた case、あとで閉じた case を見落とす |
| **Dispute を表示するたびに case を読む。読むのは 1 つの関数** | **採用**: いつも最新。新しい表も migration も要らない |

## 決定

- **1 つの関数が答える**（[customer_case.py](../../../src/riskcopilot/disputes/customer_case.py) の `verdicts`）: dispute について、支払いの顧客の case が `fraud`、`false_alarm`、`open` のどれか、または case がないか。対象にする case は、開いているもの。なければ、最後に閉じたもの。
- **3 か所に出す**: 証拠の一式（`customer_case`）、dispute のページ（「顧客の fraud case」の欄。誰が、いつ閉じたかも出す）、作業の一覧（dispute の ID の横の印: 「Case: fraud」は赤、「Case: false alarm」は地味な色、「Case: open」は静かな文字）。チップ「Case: fraud (n)」で、その行だけに絞れます（`customer_case=fraud`）。件数は、判定ごとに数えます。
- **判定は、顧客の case のもので、支払いのものではない。** 文がそう伝え、異議のある支払いがその case のアラートの 1 つだったかどうか（`payment_alerted`）も伝えます。上の 235 件のうち、アラートに入っていたのは 81 件です。
- **A2A のメッセージは残す。** 助言（`do_not_contest`、`note`）と、エージェント自身の判断を運ぶものです。ページの文は、上の欄と同じく「この顧客の Case n は、fraud として完了しています」に変えました。
- **まだ、これを使って何かを決めることはしない。** 下書きを止めるのは、今までどおり A2A の記録です。承認者の画面は変えていません。コパイロットの dispute の tool にも、この判定は渡しません。そこで使うのは、次の一歩です。
- **見える人**: dispute を読める社員。加盟店ユーザー自身の一覧と dispute には、fraud case のことは何も出ません。

## 代わりに引き受けること

- case 全体の判定なので、その支払い自体は誰も判定していない dispute にも印が付きます: 235 件のうち 154 件。だから、文言は「顧客の case」と書き、ページは、支払いがアラートに入っていたかを伝えます。将来、case が取引ごとに判定を記録するようになったら、変えるのは `verdicts` だけです。
- 一覧と件数のリクエストごとに、問い合わせが 1 つ増えます: 開いている dispute 1,050 件で、ローカルで 9 ミリ秒。

## 確かめたこと（2026-12-17）

- API を通して: dispute は「open」と言い、顧客の case を閉じたあとは「fraud」と言う（A2A の記録は作られていない）。一覧を、別の書き方の問い合わせと比べる。絞り込みと件数。加盟店ユーザーには何も出ない。管理者は 403: [test_api.py](../../../tests/api/test_api.py) の `test_a_dispute_says_what_the_customers_fraud_case_found_whenever_the_case_was_closed`。
- 印と文の、英語と日本語: [disputes.test.mjs](../../../tests/console/disputes.test.mjs)。
- ローカルのコンソールで、両方の言語: 一覧、チップ、A2A の記録がある dispute とない dispute のページ。

## コードの場所

- [src/riskcopilot/disputes/customer_case.py](../../../src/riskcopilot/disputes/customer_case.py): `VERDICTS`、`verdicts`
- [src/riskcopilot/disputes/evidence.py](../../../src/riskcopilot/disputes/evidence.py): `EvidencePack.customer_case`、`assemble`
- [src/riskcopilot/access/views.py](../../../src/riskcopilot/access/views.py): `dispute_queue`、`dispute_summary`
- [src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py): `disputes`、`disputes_summary`、`CaseVerdict`
- [src/riskcopilot/copilot/tools.py](../../../src/riskcopilot/copilot/tools.py): `_dispute_status`（判定は渡さない）
- [src/riskcopilot/console/static/js/disputes.js](../../../src/riskcopilot/console/static/js/disputes.js): `customerCaseText`、`customerCaseMark`、`customerCaseBlock`
- [tests/api/test_api.py](../../../tests/api/test_api.py)、[tests/console/disputes.test.mjs](../../../tests/console/disputes.test.mjs)
