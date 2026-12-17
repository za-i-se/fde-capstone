# ADR 0044: Dispute の「足りない証拠」と「期限」について人がすることは、記録されるステップにして、データベースが検査する

[English](../../adr/0044-what-people-do-about-a-disputes-missing-evidence-and-deadline-is-a-recorded-step.md)

- 状態: Accepted（2026-12-17）
- 要件: DSP-04、DSP-05、DSP-06、UI-03、NFR-09（RBAC）、NFR-15（監査の記録）

## 背景

コンソールは、証拠が足りない dispute、48 時間以内に期限が来る dispute、期限を過ぎた dispute を、示していました。しかし、そこで止まっていました。システムの中で、それについて何かをする手段が、ありませんでした。クライアント自身のポリシー（POL-002）は、人がすることを 3 つ挙げています。

- 証拠が足りないなら、誰かが、加盟店に依頼する。
- 「期限まで 48 時間以内の dispute は、チームリーダーにエスカレーションする。」
- 「期限を過ぎた dispute は、overdue とする。回答はしない。チームリーダーが、理由と損失を記録する。」

同じポリシーは、こうも言っています。「システムが、自分で dispute を閉じることはない。」

## 検討した選択肢

| 選択肢 | 判定 |
|---|---|
| Dispute の status に、新しい値（`accepted`、`lost`）を足す | Status は、ネットワークのファイルに従う。書き手が 2 つになると、ファイルと食い違う。ポリシーも、システムが dispute を閉じることを禁じている |
| いまある特権操作のワークフロー（提案 → 承認 → 実行）を使う | 外に効果が出る操作（返金、ブロック）のためのもので、2 人が必要。ここでは、ポリシーが 1 人（チームリーダー）を名指ししていて、システムの外には何も出ない |
| **専用のステップ: 追記だけの表で、書くのはデータベースの関数だけ** | **採用**: ケースを閉じるときと同じ型（[ADR 0031](0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.ja.md)）。どのコードの道を通っても、ルールが守られる |

## 決定

- **ステップは 3 種類**で、`dispute_steps` に入ります: `evidence_requested`、`decided`、`overdue_recorded`。ステップは、変更も削除もできません。Dispute の status には、触りません。
- **データベースの関数 `record_dispute_step` が、1 つで、判定して書きます。** Dispute の行をロックし、その時点の本人の役割を読み、ルールを確かめ、ステップを入れ、監査の行を、同じトランザクションで書きます。アプリ用の役割は、ステップを読むことと、関数を呼ぶことはできます。直接の挿入は、できません。
- **証拠の依頼**: アナリストが、期限の前に、24 時間に 1 回まで。どの文書が足りないかは、サーバーが、理由コードから求めます。ページからは送りません。加盟店のユーザーには、自分の dispute の「まだ不足」の上に、依頼が出ます: いつ、どの文書か、メモ。誰が依頼したかは、出ません。
- **加盟店ユーザーの一覧は、手を打てるものから始まります**: 証拠を依頼された open の dispute（「Evidence requested」の印が付く）、ほかの open の dispute、終わった dispute の順です。
- **判断**: チームリーダー（承認者。レベル 1 か 2）が、期限の前の 48 時間の中でだけ、`accept` か `contest` を、理由を付けて決めます。いちばん新しい判断が有効で、すべての判断が残ります。`accept` のあとは、反論文を下書きせず、モデルにも尋ねません。`contest` と決め直すと、また下書きできます。
- **過ぎた期限**: チームリーダーが、期限のあとにだけ、1 回、記録します。理由は、5 つのコードのどれかです。**損失は、dispute 自身の金額で、データベースが写します。** 金額を打ち込む人は、いません。
- **open ではない dispute と、反論をすでに提出した dispute には、何も記録しません。**
- **メモは 300 文字までで、平文の値（カード番号、電話番号、シークレット）を含むと、断ります。** 加盟店が読むからです。
- **ページは、時計を読みません。** 期限が今どこにあるか（`overdue`、`due_soon`、`later`）は、サーバーが伝えます。ページは、できる操作だけを出します。ステップが届いたときに、データベースが、もう一度判定します。
- **48 時間という数字は、2 か所にあります**（アプリと、データベースの関数）。食い違うと、テストが失敗します。

## 確かめたこと（2026-12-17）

- 役割ごと、時点ごとの、それぞれのルール。断った試みが、監査ログに記録されること: [test_dispute_steps.py](../../../tests/access/test_dispute_steps.py)（テスト 7 本）。
- アプリ用の役割の素の SQL では、ステップを挿入できない。更新と削除は、owner でも断られる。
- 受け入れた dispute: 下書きの答えは「not contested」で、モデルを呼んだ回数は変わらない。
- API 経由で、期限を時計の前後に動かして: [test_api.py](../../../tests/api/test_api.py) の `test_dispute_follow_up_goes_through_the_api_by_role_and_by_the_deadline`。
- 画面の文と印の、英語と日本語: [disputes.test.mjs](../../../tests/console/disputes.test.mjs)。

## Staging で見つけて、直したこと（2026-12-17）

Staging での最初の依頼は、記録されました。しかし、加盟店ユーザーは、その dispute を見つけられませんでした。一覧が「期限の古い順に 50 件」だったからです。この加盟店には dispute が 293 件あり、そのうち 117 件が open で、依頼された dispute は 91 番目でした。いまは、open の dispute が先に来て、依頼されたものが、さらにその前に来ます。テストでは、いちばん古い期限の、終わった dispute をその加盟店に 1 件貸して、1 件だけの一覧を求めます: [test_dispute_steps.py](../../../tests/access/test_dispute_steps.py)。

## トレードオフ

- **依頼が加盟店に届くのは、コンソールの中だけです。** メールやメッセージは、送りません。通知は、プロトタイプのほかの部分と同じく、スタブです。
- **「Accept」は、外の誰にも伝わりません。** ネットワークは、そこから何も知りません。回答の送信は、スタブです。Dispute は、ネットワークのファイルが変えるまで、`open` のままです。
- **損失は、dispute の金額です。** ネットワークの手数料や罰金は、データにありません。
- **チームリーダーは、1 人で決めます。** ポリシーが、そう定めています。2 人が必要なのは、特権操作です（[ADR 0017](0017-privileged-actions-as-state-transitions-enforced-in-the-database.ja.md)）。
- **チームリーダーは、「承認者の役割を持つ人」です。** プロトタイプにはチームがないので、どの承認者も、どの dispute についても決められます。

## コードの場所

- [src/riskcopilot/db/migrations/0029_dispute_steps.sql](../../../src/riskcopilot/db/migrations/0029_dispute_steps.sql): `dispute_steps`、`record_dispute_step`、`dispute_escalation_hours`
- [src/riskcopilot/access/dispute_steps.py](../../../src/riskcopilot/access/dispute_steps.py): `request_evidence`、`decide`、`record_overdue`、`steps_of`、`requests_for_merchant`
- [src/riskcopilot/access/scoped.py](../../../src/riskcopilot/access/scoped.py): `list_disputes`（順番、`asked_at`）
- [src/riskcopilot/access/roles.py](../../../src/riskcopilot/access/roles.py): `REQUEST_EVIDENCE`、`DECIDE_DISPUTES`
- [src/riskcopilot/access/views.py](../../../src/riskcopilot/access/views.py): `get_dispute`（`deadline`、`steps`、`evidence_requests`）、`_followed_up`
- [src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py): `ask_for_evidence`、`decide_dispute`、`record_missed_deadline`
- [src/riskcopilot/disputes/drafting.py](../../../src/riskcopilot/disputes/drafting.py): `draft_representment`（`accept` のあとは not contested）
- [src/riskcopilot/console/static/js/disputes.js](../../../src/riskcopilot/console/static/js/disputes.js): `followUpForms`、`stepsBlock`、`requestNotice`、`followUpMarks`、`askedOfMerchant`
