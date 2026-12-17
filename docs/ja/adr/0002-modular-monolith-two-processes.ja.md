# ADR 0002: コードベースは 1 つ、プロセスは 2 つ（scoring worker と API）

[English](../../adr/0002-modular-monolith-two-processes.md)

- 状態: Accepted（2026-12-12）
- 要件: NFR-07、RES-01、RES-02、RES-03、NFR-06

## 背景

課題文は、scoring が LLM に依存しないこと、どの取引も LLM のせいで遅れないことを求めています。可用性の目標は、scoring が 99.99%、コパイロットが 99.9% です。一方で、この試作は 1 人で作って、1 人で動かします。

## 検討した選択肢

1. **マイクロサービス**（ingestion、scoring、correlation、disputes、actions、copilot）。別々に拡張も配備もできますが、サービスごとに pipeline、テスト、取り決めが要ります。1 週間には、運用の負担が大きすぎます。
2. **プロセス 1 つ。** いちばん単純です。ただし scoring が、LLM のクライアントと、イベントループ、障害の範囲、依存するパッケージを共有することになります。
3. **モジュールに分けた 1 つのコードを、2 つのプロセスで動かす。** パッケージは 1 つ、イメージは 1 つ、コマンドは 2 つ: ストリームを読む scoring worker と、dispute・承認・コパイロットを出す API。

## 決定

選択肢 3 にします。モジュールは、パッケージで分けます（`ingestion`、`protection`、`scoring`、`correlation`、`disputes`、`actions`、`copilot`、`api`）。scoring worker は、LLM の gateway を import しません。テストが import の関係を調べて、これを確かめます。つまり、この独立は「約束」ではなく「構造の事実」です。

## トレードオフ

- モジュールごとに拡張したり、リリースしたりはできません。本番の設計では、scoring、correlation、コパイロットを別のサービスにします。パッケージの境界は、その切れ目になる場所に引いてあります。
- 両方のプロセスが 1 つのイメージを使うので、悪いリリースは両方に影響します。ロールバックの訓練（DRILL-03）が、これを扱います。

## コードの場所

- [src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): worker のプロセス（取引を保存する。scoring はステップ 4 で足した）
- [src/riskcopilot/api/main.py](../../../src/riskcopilot/api/main.py): API のプロセス
- [Dockerfile](../../../Dockerfile): イメージは 1 つ。どのプロセスが動くかは、コマンドで決まる
- [compose.yaml](../../../compose.yaml): `worker` と `api` のサービス
- [tests/ingestion/test_transactions.py](../../../tests/ingestion/test_transactions.py): `test_worker_does_not_load_ingestion_or_a_language_model`: worker のプロセスには、ingestion のコードも、言語モデルのコードも入っていない
