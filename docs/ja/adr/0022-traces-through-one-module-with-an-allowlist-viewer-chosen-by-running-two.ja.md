# ADR 0022: Trace は 1 つのモジュールで作り、一覧にある属性だけを外に出す。ビューアは、2 つの候補を同じ span で動かして選んだ

[English](../../adr/0022-traces-through-one-module-with-an-allowlist-viewer-chosen-by-running-two.md)

- 状態: Accepted（2026-12-14）
- 要件: OBS-01、MD-07、LEAK-03、NFR-22

## 背景

課題文は、「取引の取り込みから、scoring、ケースの作成、LLM の呼び出し、承認、操作までの、端から端までの trace」を求めています。そして、それを見せるよう求めています（「ダッシュボードか、ログの画面で見える」）。

課題文は、trace を、漏らしてはいけない出口の 1 つとしても挙げています（「ログ、trace、エラーメッセージ」）。Trace は、詳細を運ぶために作られています。言語モデル向けのよくある道具は、プロンプトの全体と答えの全体を span に記録します。Web フレームワーク向けのよくある道具は、アドレスとヘッダーを記録します。このシステムでは、プロンプトにケースのメモと取引の詳細が入ります。アドレスには、人が打ち込んだ ID が入ることがあります。

仕事は、ひと続きではありません。取引は、言語モデルのコードを読み込まないプロセスが、数ミリ秒で採点します。数時間後に、人がそのケースを見て、コパイロットに尋ね、操作を提案します。別の人が、それを承認します。取引と worker のあいだには、イベントストリームがあります。

## 検討した選択肢

**Span をどこで作るか**: 自動の計装（FastAPI、psycopg、OpenAI の SDK）と、外に出してはいけないものを取り除くフィルター。または、span を作れるただ 1 つの場所である自前のモジュールと、存在する属性の名前の一覧。

**Trace が、どうやってイベントストリームを越えるか**: 越えない（trace は 2 つで、取引の ID でつなぐ）。または、trace の文脈を、メッセージのヘッダーに入れる。

**どの取引を trace するか**: 全部。ランダムな一部。または、ingestion のときに取引の ID で選んだ一部と、alert を出したすべての取引。

**Trace を、どこに保存して、どこで見るか**: Arize Phoenix。Jaeger。または、自前の PostgreSQL の表と、コンソールの画面。

## 決定

- **Span を作って送るのは、OpenTelemetry**（SDK と、OTLP/HTTP の exporter。パッケージは 3 つ）。そうすると、ビューアは、アドレス 1 つの問題になります。
- **すべての span を、1 つのモジュールが作ります**（[tracing.py](../../../src/riskcopilot/tracing.py)）。存在する属性の名前は、`ALLOWED` にあるものだけです: ID、件数、版、結果、所要時間。文字は、ログの行と同じ網を通し、200 文字で切ります。失敗した span が記録するのは、エラーの種類で、メッセージは決して記録しません。`SafeExporter` が、出口でもう一度、同じルールを当てます。だから、モジュールを通らずに作られた span も、ふるいにかかります。アプリのほかのファイルが OpenTelemetry の API を使うと、テストが失敗します。
- **自動の計装は使いません。** モデルの呼び出しは、gateway が作る 1 つの span です。目的、モデル、結果、トークンの数、秒数を持ちます。プロンプトと答えには、属性の名前がありません。だから、消し忘れた設定のせいで記録されることは、ありえません。リクエストの名前は、route のパターンです（`POST /api/actions/{action_id}/approve`）。ID は属性であって、名前の一部には決してなりません。
- **Trace の文脈は、メッセージのヘッダーで運びます**（`traceparent`）。だから、ingestion と worker は、1 つの trace です。
- **Trace するもの: ingestion のときに ID で選んだ取引の一部（既定で 5%）と、alert を出したすべての取引**（選ばれていたかどうかを問わない）。Worker は、仕事のあとで、自分で測った時刻から span を作ります。だから、trace しない取引にかかるのは、時計を 2 回読むことだけです。
- **人があとでする仕事は、それぞれ別の trace で、ID でつなぎます。** Worker の span は、alert が入ったケースを名指しします。操作の提案は、そのケースを名指しします。操作のどのステップも、その操作を名指しします。API の答えは、すべて、その trace の ID を運びます（`X-Trace-Id`）。
- **Trace が、仕事を止めることは決してありません。** Span は、裏で送ります。ビューアが答えないときや、待ち行列がいっぱいのときは、捨てます。アドレスが設定されていなければ、何も作りません。
- **ビューア: Arize Phoenix。** 1 つの版に固定し、頼まれたときだけ起動します（`make traces`）。Trace を受け取って見せること以外の機能は、すべて止めてあります（下を参照）。

## 測った結果（2026-12-14）

数字は、すべて [tracing_evidence.py](../../../scripts/tracing_evidence.py) によるもので、[tracing.json](../../evidence/tracing.json) に書いてあります。小さいデータセット（取引 6,000 件）を、ingestion、本物のイベントストリーム、worker に通しました。デモ用のユーザーが、設定したモデルで、コパイロットに 1 問尋ねました。支払いの保留を、提案し、承認し、実行し、解除しました。

**ビューアに届き、その API から読み戻したもの**

| 検査 | 結果 |
|---|---|
| ビューアの中の span | 4,307 |
| Ingestion で選ばれた取引 | trace は 1 つ: `ingest.publish`、`worker.transaction`、`worker.score`、`worker.store` |
| Ingestion から trace された取引 | 6,000 件中 298 件（設定: 5%） |
| Trace があり、ケースを名指ししている alert | 1,086 件中 1,086 件 |
| コパイロットへの質問 | trace は 1 つ: リクエスト、`copilot.answer`、`llm.call` が 2 つ、`copilot.tool` が 1 つ（`merchant_profile`）。入力 3,153 トークン、出力 268 トークン |
| 操作 | 2 人による 3 つのリクエスト。`action.id` で一緒に見つかる: 提案、承認、検証。提案は、そのケースを名指しする |
| どれかの span の中の、仕込んだ値（データセットの canary） | 0 |
| どれかの span の中の、カード番号の形や、ほかの機密のデータの形 | 0 |
| 一覧にない属性の名前 | 0 |
| どれかの span の中の、質問の文章 | 見つからない |

**2 つのビューア**は、同じコードから、同じ span を受け取りました。変えたのは、アドレスだけです。

| | Arize Phoenix 23.0.0 | Jaeger 2.23.0 |
|---|---|---|
| 受け取ったもの | 1,330 個の trace の中の、pipeline の span 4,288 個 | 1,330 個の trace の中の、pipeline の span 4,288 個 |
| コンテナのメモリ | 待機中 513 MiB、span のあと 525 MiB | span のあと 31 MiB、読み戻したあと 65 MiB |
| ディスク上のイメージ | 1.45 GB | 169 MB |
| ライセンス | Elastic License 2.0 | Apache 2.0 |
| ここでの起動の仕方で、再起動のあとも trace を保つか | はい（volume の中のファイル） | いいえ（メモリ） |
| モデルの呼び出しを、モデルの呼び出しとして見せるか（モデル、トークン、trace ごとの費用） | はい | いいえ（ふつうの span の属性） |
| 出荷時の状態で、trace 以外にすること | 利用状況の分析を送る、フォントとモデルの価格を取ってくる、Web にアクセスできてシェルも使えるアシスタント、モデルの playground、コードの sandbox、MCP サーバー | 何もしない |

3 つ目の選択肢（自前の表）は、作っていません。新しいサービスは要りませんが、書き込みの処理、保存期間のルール、trace を時間に沿った棒として描く画面を、書いてテストする必要があります。その部分は、ビューアがうまくやります。自前の表は、代わりの手として残してあります: `SafeExporter` は、どの exporter も包めるので、PostgreSQL に書くのは、その後ろに exporter を 1 つ足すだけです。

**決め手: Phoenix。** 取引の trace は、どちらも同じようによく見せます。このシステムで人が開く trace は、ほとんどがコパイロットのものです。そこでは、Phoenix が、モデルに何を頼んだかを、大事な言葉で見せます（どのモデルか、何トークンか、どれだけかかったか、費用はいくらか）。こちらのコードが、1 つのビューアのためだけに属性に名前を付ける必要がありません。その代償は、大きさ、ライセンス、既定でしていることです。

**止める必要があったもの。** 最初に起動したとき、ビューアは、すべての span を断りました（このイメージは、ローカルの機械より広く待ち受けると、認証を有効にする）。また、起動時の報告には、利用状況の分析、Web にアクセスできるアシスタント、サーバーの上のシェル、GitHub の道具が、有効として並んでいました。[compose.yaml](../../../compose.yaml) の 12 個の設定が、これらを止めます。そのあとの起動時の報告は、それぞれを無効として挙げます。ビューアが span を断っているあいだも、実行は、ingestion、worker、API を、エラーなしで進みました。失ったのは span だけです。これは、望んだとおりの動きです。

**Trace が worker にかける費用**（1 件の取引の、読み取り、scoring、trace。保存は 3 つとも同じなので除く。取引 6,000 件、3 回の実行の真ん中）:

| | Trace した取引 | 取引 1 件あたりの平均 | 中央値 | 99 パーセンタイル |
|---|---|---|---|---|
| Trace なし | 0 | 15.5 µs | 15.3 µs | 19.8 µs |
| 既定（5% と、すべての alert） | 1,556 | 78.1 µs | 22.0 µs | 206.1 µs |
| すべての取引 | 6,000 | 209.8 µs | 198.9 µs | 245.3 µs |

Trace した取引 1 件には、約 0.19 ms かかります（span は 3 つ）。Trace しない取引には、測れるほどの費用はかかりません。このループですべての取引を trace すると（1 秒に約 5,000 件）、ビューアへの待ち行列がいっぱいになり、span が捨てられました。Worker は遅くなりませんでした。既定の割合での pipeline の実行では、何も捨てられませんでした。

## トレードオフ

- **「端から端まで」は、1 つの trace ではなく、ID でつないだ複数の trace です。** Ingestion から保存された alert までは、1 つの trace です。そのあとで人がケースについてすること（質問、提案、承認）は、それぞれ別の trace です。取引の trace からはケースの ID で、互いには操作の ID で見つかります。数時間にわたる、複数の人をまたぐ 1 つの trace には、ケースと一緒に trace の文脈を保存する必要があります。これは作っていません。
- **コパイロットへの質問の span は、ケースを名指ししません。** 会話の対象は、自由な文章です。答えの tool の呼び出しは、trace にあります。それがどのケースについてだったかは、span ではなく、会話の記録にあります。
- **新しい属性には、一覧に 1 行が要ります。** それが狙いですが、手間でもあります: 役に立つのに誰も一覧に入れなかったものは、記録されません。
- **自動の計装より、詳しさは落ちます。** データベースのクエリごとの span はありません。遅いリクエストについて分かるのは、どのステップが遅かったかで、どのクエリが遅かったかではありません。
- **Phoenix のライセンスは Elastic License 2.0 で、オープンソースのライセンスではありません。** 使うことも、変えることもできますが、ホストしたサービスとして他人に提供することはできません。チームが自分で使う道具には、これで合います。
- **Phoenix は大きいです**（ディスクで 1.45 GB、メモリで 0.5 GB）。頼まれたときだけ起動する道具としては、大きいです。
- **12 個の設定は、この版に合わせたものです。** あとの版は、既定で有効なものを足すかもしれません。版は固定してあり、更新するときは、起動時の報告を読み直します。
- **ビューアのメニューには、今も playground とチャットの項目が出ます。** モデルのプロバイダーを 1 つも許さず、鍵もないので、呼び出す先がありません。その状態で何をするかは、試していません。
- **ビューアには、認証がありません。** ほかのローカルのサービスと同じです。ポートは、ローカルの機械にだけ開けてあります。共有の配備では、認証を有効にして、プロセスに鍵を渡す必要があります。その鍵を送る処理は、作っておらず、試してもいません。
- **Span は、スタッフの ID と、取引、加盟店、ケース、操作の ID を持ちます。** これらは識別子で、平文の値ではありません。それでも、ビューアは、社内のシステムとして扱うべきです。
- **ビューアは、CI の一部ではありません。** テストは、メモリの中の span を確かめます（何が入っているか、何でつながるか、止まった collector が何も止めないこと）。Span が本物のビューアに届くことは、証拠のスクリプトで、手で確かめます。
- **Worker への費用は、データベースを除いて測りました。** 取引の経路の全体に対して trace がどれだけかかるかは、負荷テスト（P1d）で測ります。
- **保存期間は、設定していません。** ビューアは、volume を消すまで、受け取ったものを持ち続けます。

## コードの場所

- [src/riskcopilot/tracing.py](../../../src/riskcopilot/tracing.py): `ALLOWED`、`safe_attributes`、`SafeExporter`、`configure`、`sampled`、`span`、`record`、`headers`、`trace_id`
- [src/riskcopilot/ingestion/runner.py](../../../src/riskcopilot/ingestion/runner.py): span `ingest.publish` と、メッセージのヘッダー
- [src/riskcopilot/stream/bus.py](../../../src/riskcopilot/stream/bus.py)、[kafka.py](../../../src/riskcopilot/stream/kafka.py)、[memory.py](../../../src/riskcopilot/stream/memory.py): メッセージのヘッダー
- [src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): `_trace`（`worker.transaction`、`worker.score`、`worker.store`）、`worker.correlate`
- [src/riskcopilot/llm/gateway.py](../../../src/riskcopilot/llm/gateway.py): `llm.call`。[src/riskcopilot/copilot/tools.py](../../../src/riskcopilot/copilot/tools.py): `copilot.tool`
- [src/riskcopilot/api/main.py](../../../src/riskcopilot/api/main.py): リクエストの span と `X-Trace-Id`。[src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py): `copilot.answer`、`action.propose`、`action.step`。[src/riskcopilot/access/views.py](../../../src/riskcopilot/access/views.py): `dispute.draft`
- [src/riskcopilot/config.py](../../../src/riskcopilot/config.py): `trace_endpoint`、`trace_sample_ratio`、`trace_project`
- [compose.yaml](../../../compose.yaml): `phoenix` のサービスと、その設定。[Makefile](../../../Makefile): `traces`
- [tests/test_tracing.py](../../../tests/test_tracing.py)、[tests/api/test_tracing_api.py](../../../tests/api/test_tracing_api.py)、[tests/stream/test_stream.py](../../../tests/stream/test_stream.py)（本物のブローカーの上でのヘッダー）
- [scripts/tracing_evidence.py](../../../scripts/tracing_evidence.py)、[docs/evidence/tracing.json](../../evidence/tracing.json)
