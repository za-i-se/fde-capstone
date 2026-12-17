# ADR 0046: Alert は、case を閉じるときに、自分の outcome を持つ

[English](../../adr/0046-an-alert-gets-its-own-outcome-when-its-case-is-closed.md)

- 状態: Accepted（2026-12-18）
- 要件: OBS-03（false positive rate）、FBK-01（学習に要る判断）、UI-03、NFR-09（RBAC）

## 背景

Case は、fraud か誤検知か、1 つの outcome を付けて閉じます（[ADR 0031](0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.ja.md)）。これまで、case の alert はすべて、その outcome で数えていました。Case は 1 人の顧客の alert をすべて集めます。不正の被害にあった顧客は、自分でも支払いをしています。つまり、同じ case に、不正の支払いと正しい支払いが混ざります。そういう case を fraud として閉じると、正しい支払いも不正として数えられ、precision が実際より良く見えていました。

## 検討した案

| 案 | 判断 |
|---|---|
| 閉じる前に、case を 2 つに分ける | 同じ事実のために、アナリストの作業が増える。「顧客ごとに open の case は 1 つ」も崩れる |
| Case に 3 つめの outcome「混在」を作る | 違いがあることは分かるが、どの支払いかは分からない。数字も、支払いを数えられないまま |
| **Alert ごとに outcome を持ち、case を閉じるときに書く** | **採用**: 列が 1 つ増えるだけ。聞くのは 1 回。数字は支払いを数える |

## 決定

- **Fraud として閉じるときに、どの支払いが不正だったかを聞く。** Case の alert を並べ、それぞれに「不正」のチェックを入れておきます。アナリストは、不正ではなかった支払いのチェックを外します。何も外さなければ、これまでと同じ 2 回の操作です。誤検知として閉じる操作は、変えていません。
- **Alert が、自分の outcome を持つ**（`alerts.outcome`、migration 0030）。書くのは、データベースの関数 `close_case` だけで、case を閉じるのと同じトランザクションです。アプリ用の役割は、alerts を更新できません。分けられるのは、その case の alert だけ。Fraud として閉じるときだけ。少なくとも 1 件は不正のまま残します（残らない case は、誤検知です）。
- **Case の outcome は、そのまま。** 支払いを分けて fraud として閉じた case も、fraud として閉じた case 1 件です。監査ログの行に、分けた支払いの件数が入ります。
- **数字は、まず alert を読む。** View の `metrics.alerts` と `metrics.model_quality_by_week` は、alert の outcome を使い、なければ case の outcome を使います（この変更より前に閉じた case）。Overview、Grafana のパネル、drift の検査は、この view を読みます。だから、precision と false positive rate は、どこでも同じ定義で、支払いごとに数えたものになります。
- **閉じた case に出す**: alert ごとに「不正」「不正ではない」の印が付きます。

## 確認（2026-12-18）

- データベースで: ほかの case の支払い、case の支払い全部、誤検知の case で分けた支払いは、断られ、何も変わらない。そのあと、alert はそれぞれ outcome を持ち、監査ログの行に件数が入り、Overview と週ごとの view は、分けた支払いを誤検知として数える: [test_metrics.py](../../../tests/monitoring/test_metrics.py) の `test_a_case_closed_as_fraud_sets_payments_apart_and_every_number_counts_each_alert`。
- API を通して: 422、403、そのあと、alert ごとの outcome を持って閉じる: [test_api.py](../../../tests/api/test_api.py) の `test_a_case_is_closed_as_fraud_with_the_payments_that_were_not_fraud_set_apart`。
- 英語と日本語の文言: [cases.test.mjs](../../../tests/console/cases.test.mjs)。
- ローカルの console で、両方の言語で: alert 4 件の case を、2 件を分けて閉じた。Overview の判定済みの alert は、不正 3,706・誤検知 628 から、3,708・630 になった。

## コードの場所

- [src/riskcopilot/db/migrations/0030_alert_outcome.sql](../../../src/riskcopilot/db/migrations/0030_alert_outcome.sql): `alerts.outcome`、`close_case`、2 つの view
- [src/riskcopilot/access/notes.py](../../../src/riskcopilot/access/notes.py): `close_case`
- [src/riskcopilot/access/views.py](../../../src/riskcopilot/access/views.py): `get_case`（alert ごとの `outcome`）
- [src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py)、[schemas.py](../../../src/riskcopilot/api/schemas.py): `close_case`、`CloseIn.not_fraud`
- [src/riskcopilot/console/static/js/cases.js](../../../src/riskcopilot/console/static/js/cases.js): `fraudQuestion`、`closeAsFraudLabel`、`closedText`、`judged`
- [src/riskcopilot/monitoring/overview.py](../../../src/riskcopilot/monitoring/overview.py): `risk_overview`（`false_positives`）
