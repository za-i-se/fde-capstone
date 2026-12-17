# ADR 0004: イベントストリームは Redpanda（Kafka の API）

[English](../../adr/0004-redpanda-event-stream.md)

- 状態: Accepted（2026-12-12）。代わりの手を、下に決めてあります。
- 要件: ING-02、RES-06、RES-07、NFR-16、NFR-17

## 背景

トークンにした取引は、ingestion から scoring worker へ流れます。課題文は、イベントがたまったあとや、ブローカーが落ちたあとに、イベントを失わず、ケースを重複させずに読み直せること、そして scoring の遅れを測ることを求めています。本番で想定するのは、Kafka と同じ種類のログです（Kafka か、Kafka のエンドポイントを通した Azure Event Hubs）。

## 検討した選択肢

1. **Redpanda。** Kafka の API を、コンテナ 1 つで出します。JVM も ZooKeeper も要りません。offset と consumer の遅れ（lag）が最初から備わっているので、読み直しと遅れの計測を、本番と同じ仕組みで見せられます。クライアントのコードは、Kafka と同じです。
2. **Redis Streams。** 軽くて、なじみがあります。ただし、既定の保存の設定だと、落ちたときに直前の書き込みを失うことがあります。保存の設定を調整しないかぎり、「イベントを失わない」という主張が弱くなります。
3. **プロセスの中の待ち行列。** ブローカーを動かさずに済みます。ただし、ブローカーの障害を、まったく再現できません。
4. **Apache Kafka。** 本物です。ただし、ノート PC で動かすには重いです。

## 決定

Docker Compose の上の Redpanda にします。配信は at-least-once（少なくとも 1 回）です。consumer は冪等です（どのイベントにも ID があり、同じ ID の 2 回目の書き込みは、データベースが断ります）。つまり、「ちょうど 1 回」は、ブローカーの機能ではなく、ストリームとデータベースを合わせた、端から端までの性質です。

## トレードオフ

- メモリを約 1 GB 使います。作者が使ったことのない道具でもあります。
- **代わりの手:** ステップ 3 で、Redpanda のせいで 1 時間以上進めなくなったら、Redis Streams に切り替え、理由を新しい ADR に残します。
- ストリームに出すのは、トークンにしたデータだけです（トークンにするのは、ストリームの手前）。だから、ブローカーは、平文のデータの境界の外にあります。

## コードの場所

- [compose.yaml](../../../compose.yaml): `redpanda` のサービス
- [src/riskcopilot/stream/bus.py](../../../src/riskcopilot/stream/bus.py): 2 つのインターフェース（`Producer`、`Consumer`）と、トピックの名前
- [src/riskcopilot/stream/kafka.py](../../../src/riskcopilot/stream/kafka.py): Kafka のプロトコルを話すブローカーの上の実装
- [src/riskcopilot/stream/memory.py](../../../src/riskcopilot/stream/memory.py): テストと CI で使う、メモリの中の実装
- [tests/stream/test_stream.py](../../../tests/stream/test_stream.py): 本物のブローカーの上で、確定のあとの再開と、新しい group による読み直し
