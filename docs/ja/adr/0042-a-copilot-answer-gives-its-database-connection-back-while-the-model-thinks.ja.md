# ADR 0042: コパイロットの答えは、モデルが考えているあいだ、データベースの接続を返す

[English](../../adr/0042-a-copilot-answer-gives-its-database-connection-back-while-the-model-thinks.md)

- 状態: Accepted（2026-12-16）。ADR 0028 が測ったボトルネック（リクエストが、モデルが考えているあいだ、接続を持ち続ける）への答えです。
- 要件: NFR-05（同時に 300 人のアナリスト）

## 背景

40 の接続を持つ API のプロセス 1 つに、300 人。モデルは代役です。結果は、次のとおりでした: 1,126 回のリクエストのうち 194 回が失敗。P95 は 85 秒。接続を求めた 812 回のうち 641 回が待った。コパイロットの答えは、モデルがかける 4〜6 秒のあいだ、接続 1 つと、40 個のスレッドのうち 1 つを持ち続けていました。そのため、待ち行列の画面が、その後ろで待っていました。

## 検討した選択肢

1. **接続とプロセスを増やす。** プロセスが 6 つあれば足ります。ただし、接続 1 つごとに、データベースのメモリを使います。無駄も、そのまま残ります。
2. **コパイロットを非同期にする。** アクセス、tool、監査の道の全体が、同期の作りです。今やるには、大きすぎる変更です。
3. **接続を借りるのは、レコードを読み書きするあいだだけにする**（採用）。

## 決定

- チャットの route は、セッションを確かめるのに使った接続を、すぐに返します。答えは、`LentConnection` の上で作ります: 最初に使うときに pool から取り、モデルを呼ぶ直前に、gateway が確定して返し、そのあとで取り直します。
- API は、40 個ではなく、200 個のスレッドで動きます（`api_threads`）。待っているスレッドが使うのは、メモリで、接続ではありません。
- ほかの route は、すべて、変えていません。

## 確かめたこと（2026-12-16）

- 変更のあとの、同じテスト: リクエスト 17,085 回で、失敗は 0。待ち行列の画面の P95 は、79 ms と 56 ms。答えの P95 は、5.3 秒。接続を求めた 27,975 回のうち、待ったのは 55 回で、合わせて 0.4 秒（[load-test.json](../../evidence/load-test.json)、`copilot_with_300_people_on_one_process_after_giving_the_connection_back`）。
- テストが、モデルに尋ねているあいだに使われている接続を数えます: 0 です。

## トレードオフ

- **答え 1 つは、1 つではなく、いくつかのトランザクションになります。** 質問と、モデルの呼び出しの前に書いた監査の行は、あとのステップが失敗しても、確定されています。Tool は、回ごとに、その回のスナップショットを読みます。何も変えないコパイロットにとっては、これが、残したい記録です。
- **本物のモデルで、300 人では試していません。** 次の限界は、プロバイダーの呼び出しの上限です（ここでは、1 秒に約 45 個の答え）。

## コードの場所

- [lent.py](../../../src/riskcopilot/db/lent.py): `LentConnection`
- [gateway.py](../../../src/riskcopilot/llm/gateway.py): `LlmGateway.converse` が、モデルを呼ぶ前に、接続を返す
- [routes.py](../../../src/riskcopilot/api/routes.py): `user_briefly`、`chat`
- [main.py](../../../src/riskcopilot/api/main.py): `lifespan` が、スレッドの数を設定する。[config.py](../../../src/riskcopilot/config.py): `api_threads`
- テスト: [test_lent.py](../../../tests/db/test_lent.py)、[test_api.py](../../../tests/api/test_api.py) の `test_the_copilot_holds_no_database_connection_while_the_model_thinks`
