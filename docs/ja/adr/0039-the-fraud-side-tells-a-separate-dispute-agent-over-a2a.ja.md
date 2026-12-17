# ADR 0039: ケースが不正と確定したら、不正の側が、別の dispute agent に、A2A で伝える

[English](../../adr/0039-the-fraud-side-tells-a-separate-dispute-agent-over-a2a.md)

- 状態: Accepted（2026-12-16）。ADR 0019（コパイロット）、ADR 0021（ケース）、ADR 0024（dispute の証拠と下書き）、ADR 0036（Azure Container Apps の staging）の上に作ります。
- 要件: AGT-02（不正の agent と dispute の agent のあいだの、agent どうしの通信）、AGT-01 の一部（2 つの agent が、1 つのケースの文脈を共有する）、SEC-19（外から届くものは、データ）

## 背景

課題文は、不正と確定したケースが、関連する dispute を自動で更新することを求めています。その手段は、不正の agent と dispute の agent のあいだの通信です。これまで、2 つの側が出会うのは、データベースの中だけでした: ケースを不正として閉じたアナリストと、同じ顧客のチャージバックについて representment を下書きしたアナリストは、互いの仕事を見ていませんでした。いちばん悪い結果は、こちらのチームがたった今不正と確定した支払いについて、「カードの持ち主が、この支払いをした」と書いた手紙が、ネットワークに届くことです。

研修では、A2A（Agent2Agent）を学びました。公開されたプロトコルです: agent は、何ができるか、どこにあるかを書いた Agent Card を公開します。ほかの agent は、HTTP の上の JSON-RPC 2.0 でメッセージを送り、状態と結果を持つ Task を受け取ります。持ち主は、2 つの側を、1 つのプロセスの中の 2 つの関数ではなく、このプロトコルで話す別々のサービスにするよう求めました。

## 検討した選択肢

1. **API の中の関数の呼び出し**（ケースを閉じ、同じコードの中で dispute を更新する）。いちばん単純で、すでにトランザクションの中にあります。ただし、2 つ目の agent がなく、agent どうしの通信として見せるものが、何もありません。要件は、「設計のみ」のままになります。
2. **ストリーム（Redpanda）の上のメッセージ**を、dispute の worker が読む。確実で、すでに動いています。ただし、独自の形式です: カードも、タスクも、何をしたかを伝える答えも、ありません。
3. **API と、別の dispute agent のあいだの A2A。Outbox を使う。** Dispute agent は、専用のカードを持つ、独立したサービスです。不正の側は、ケースを閉じるのと同じトランザクションの中で、メッセージを書きます。送信の処理が、それを届けます。動く部品は増えますが、どれも小さく、1 つずつ確かめられます。
4. **MCP**（Model Context Protocol）。MCP は、モデルを、道具とデータにつなぎます。「コパイロットが tool を呼ぶ」には、合った形です。このプロジェクトは、それを、gateway の後ろの、自前の tool の一覧で、すでに行っています（ADR 0019）。MCP は、2 つの agent のあいだのプロトコルではないので、AGT-02 への答えにはなりません。MCP は、足しませんでした: コパイロットの tool は、同じプロセスの中にあります。同じ呼び出しのために 2 つ目のプロトコルを足すと、守るべきサーバーが 1 つ増え、アナリストに見えるものは、何も増えません。

## 決定

選択肢 3 にします。

- **Dispute agent**（`riskcopilot.agents.dispute_agent`）は、別の FastAPI のサービスです。`/.well-known/agent-card.json` を出します: skill は 1 つ（`fraud_confirmed`）、`/a2a` のエンドポイントのアドレス、bearer 認証。カードには、agent の秘密鍵で署名します（JWS。正規化した JSON に対する EdDSA）。不正の側が持つのは、公開鍵だけです。
- **`/a2a`** が受け付けるのは、正しいトークン（一定時間で比べる）の付いた `message/send` だけです。トークンがなければ、401 で答え、拒否の行を監査ログに書きます。誤ったメソッドや、誤った skill は、JSON-RPC のエラーです（-32601、-32602）。メッセージの ID が、タスクの ID です。だから、2 回送られたメッセージは、同じタスクです。
- **Agent が信じるのは、メッセージではなく、データベースです。** Finding（所見）を記録するのは、そのケースが存在し、不正として閉じられているときだけです。対象は、そのケース自身の顧客の、open の dispute だけです。メッセージの中の、ほかの顧客の取引は、「無視した」として数えます。不正として閉じられていないケースには、失敗のタスクを返し、何も記録しません。
- **記録するもの**: `dispute_findings` に、dispute とケースごとに 1 行。助言が付きます。
  - `do_not_contest`: 理由コードが不正である dispute（ネットワークのコードが「承認していない」と言い、こちらも同意している）
  - `note`: それ以外

  新しい行ごとに、監査の行があります。Dispute の状態は、変えません: 状態は、ネットワークに従います（open、responded、won、lost）。チャージバックを受け入れるのは、人の判断です。
- **Agent 自身の判断。モデルを使います。** 理由が不正ではない dispute（助言は `note`）について、確定した不正が何を意味するかは、読み取りの問題です: 異議が出ている支払いは、不正な支払いの 1 つか。加盟店の証拠は、まだ成り立つか。Agent は、不正の側に答えを返したあとで、モデルに、次のものを渡します。
  - その dispute の出典（下書きが受け取るものと同じ。ポリシーには hybrid search を使う）
  - 不正のケースについての、こちらの記録（ケース、誰がいつ閉じたか、その顧客の支払いの ID・金額・時刻・加盟店。顧客を名指しするものは、何もない）

  そして、出典つきの主張を 2〜4 個と、提案を 1 つ求めます: `accept`、`contest`、`review`。主張は、下書きの主張と同じように、1 つずつ出典と照らし合わせます。合わない主張は、落とします。1 つも残らなければ、判断はありません。モデルが使えないときは、finding に、その理由を記録します。1 つのメッセージにつき、判断する dispute は 5 件までです。提案は、dispute の画面に表示されます。それだけでは、何も変えません。
- **そこから起きること**: Dispute の画面に、"From the fraud side" として、ケース、誰が確定したか、助言が出ます。Dispute の作業の一覧でも、その行に同じ言葉の印が付き（助言が `do_not_contest` のときは赤）、その行だけに絞り込めます。加盟店ユーザー自身の一覧には、何も出ません。`do_not_contest` の dispute について representment の下書きを頼むと、モデルには尋ねず、ケースの番号を付けて `not_contested` と答えます。
- **不正の側**は、ケースを閉じるのと同じトランザクションの中で、メッセージを `a2a_outbox` に書きます: 両方があるか、どちらもないかです。API の中のスレッドが、5 秒ごとに、待っているものを送ります: カードを読み、署名と、カードが設定したアドレスに仕事を送るようになっていることを確かめます。そのあと、トークンを付けて `message/send` を送り、タスクの状態と結果を保存します。Agent がいないときや、カードの検査に通らないときは、メッセージは pending のままです。10 回試したあとは failed になり、ケースの画面に表示されます。
- **個人に関わるものは、何も運びません**: メッセージが持つのは、ケースの ID、取引の ID、アナリストのユーザー ID、時刻です。名前も、カードも、トークンも、文章も、ありません。

## 確かめたこと（2026-12-16）

- テスト。両方のサービスを、本物として動かします（dispute agent は、テスト用のクライアントを通す。置き換えるのは、ネットワークだけ）。
  - カードは検査に通る。別のアドレスのとき、skill がないとき、別の鍵のとき、署名がないときは、通らない
  - トークンがないとき、誤っているときは 401 で、記録される
  - ほかのメソッドと skill は、JSON-RPC のエラーになる
  - ケースを不正として閉じると、メッセージが書かれ、送信の処理が届け、finding が 1 回記録される。2 回目の送信は、新しいものを何も記録しない
  - メッセージは 5 つのキーだけを持ち、機密の形はない
  - そのあと、不正の dispute は `not_contested` になり、モデルには尋ねていない
  - 改ざんしたカードには、何も送らない
  - いない agent には、やり直す。10 回試すと、メッセージは failed になる
  - 不正として閉じられていないケースには、失敗のタスクが返り、記録はない
- 判断のテスト: モデルは、dispute の文書の隣に、不正のケースについてのこちらの記録を受け取る。機密の形はない。出典が支える主張は残り、作り物の金額を含む主張は落とされる。提案は保存され、finding と一緒に返る。Dispute は open のまま。監査の行が書かれる。モデルが失敗しても、タスクは完了し、finding が、判断がない理由を伝える。
- ローカルで、本物のモデルで: ケース 2281 を不正として閉じました。Dispute CB-67295（商品が届かない）について、agent は `accept` を提案しました。主張は 2 つで、どちらも出典と合っていました: 異議が出ている支払い T-0022574 は、不正と確定した支払いの 1 つです。
- ローカルで、本物の API とコンソールを通して: u-analyst-1 が、ケース 2280 を不正として閉じました。4 秒後にタスクが完了し、2 件の dispute に伝わりました（1 件は `do_not_contest`、1 件は `note`）。Dispute には、finding が表示されます。"Draft the representment" は、"Not contested: case 2280 confirmed this payment as fraud" と答えました。

## トレードオフ

- **提案は、モデルの読み取りです。** 検査が証明するのは、主張が名指しするもの（ID、金額、日付）が出典にあることです。提案が主張から導かれることは、証明しません。提案は、提案として表示します。不正の dispute についてのルールは、提案に左右されません。
- **判断は、まとめて評価してはいません。** 数字を作り上げるモデルを使ったテストと、ローカルでの本物の dispute で確かめました。Representment の下書きには、測った評価があります（ADR 0024）。
- **不正の側は、A2A のクライアントで、それ自体は agent ではありません。** Agent Card を持たず、判断もしません: ケースを閉じるのは、アナリストです。お金を左右するルールは、固定で、テストできるままです: 不正の dispute は、モデルが何と言っても、争いません。モデルは、読み取りが必要な場所で使います: ほかの dispute についての dispute agent の判断、コパイロット、下書きの手紙。
- **Skill は 1 つ、向きは 1 つです。** Dispute agent は、呼び返しません。課題文が名指しするほかの agent（ring の調査、加盟店のリスク）は、別のサービスにしていません。カードと outbox が、それらを足すときの型です。
- **トークンと署名の鍵は、Key Vault に置いた、共有のシークレットです。** 交換は、手で行います。本番のシステムなら、2 つのサービスのあいだで workload identity を使います。
- **ケースを閉じてから finding まで、最大 5 秒の遅れがあります。** Dispute の側のアナリストには、次の更新で見えます。
- **あとでケースが開き直されても、finding は取り下げません。** この版では、ケースを開き直すことができません。
- **Outbox には、専用の画面がありません。** 失敗したメッセージは、そのケースにだけ表示されます。

## コードの場所

- [src/riskcopilot/agents/card.py](../../../src/riskcopilot/agents/card.py): `card_for`、`sign`、`verified`、`canonical`
- [src/riskcopilot/agents/dispute_agent.py](../../../src/riskcopilot/agents/dispute_agent.py): `create_app`、`agent_card`、`a2a`
- [src/riskcopilot/agents/findings.py](../../../src/riskcopilot/agents/findings.py): `FraudConfirmed`、`record`、`findings_of`
- [src/riskcopilot/agents/assessment.py](../../../src/riskcopilot/agents/assessment.py): `INSTRUCTIONS`、`Assessment`、`fraud_case_record`、`assess`、`assess_all`
- [src/riskcopilot/agents/outbox.py](../../../src/riskcopilot/agents/outbox.py): `enqueue`、`deliver`、`MAX_ATTEMPTS`
- [src/riskcopilot/access/notes.py](../../../src/riskcopilot/access/notes.py): `close_case`（同じトランザクションの中で、outbox に入れる）。[api/main.py](../../../src/riskcopilot/api/main.py): `start_sender`
- [src/riskcopilot/disputes/drafting.py](../../../src/riskcopilot/disputes/drafting.py): `NOT_CONTESTED`、`draft_representment`
- [src/riskcopilot/access/views.py](../../../src/riskcopilot/access/views.py): `_fraud_side`、`dispute_queue`、`dispute_summary`
- [src/riskcopilot/console/static/js/disputes.js](../../../src/riskcopilot/console/static/js/disputes.js): `findingsBlock`、`fraudSideMark`。[cases.js](../../../src/riskcopilot/console/static/js/cases.js): `a2aBlock`
- [src/riskcopilot/db/migrations/0026_agent_to_agent.sql](../../../src/riskcopilot/db/migrations/0026_agent_to_agent.sql)、[0027_dispute_agent_assessment.sql](../../../src/riskcopilot/db/migrations/0027_dispute_agent_assessment.sql)
- [tests/access/test_a2a.py](../../../tests/access/test_a2a.py)。[tests/api/test_api.py](../../../tests/api/test_api.py): `test_open_disputes_with_a_finding_from_the_fraud_side_are_marked_and_can_be_listed_alone`
