# ADR 0030: 検索の絞り込みは、チャンクに付けたラベル。全文検索の側にも、ベクトルの側にも、同じようにかける

[English](../../adr/0030-search-filters-are-labels-on-the-chunk-applied-to-both-sides.md)

- 状態: Accepted（2026-12-15）。ADR 0014 を広げます。
- 要件: SRCH-02

## 背景

課題文は、「メタデータによる絞り込み（加盟店、理由コード、支払い方法、日付）つきの」hybrid search を求めています。これまで、検索は、加盟店、dispute、本人が見てよいもので絞り込めました。理由コードと支払い方法は、文書ではなく、dispute のものです。日付は、文書のものです。3 つのどれも、チャンクにはありませんでした。

Hybrid search は、2 つの順位を合わせます: PostgreSQL の全文検索からの順位と、ベクトルの置き場所からの順位（[ADR 0014](0014-hybrid-search-local-embeddings-vectors-without-text.ja.md)）。ベクトルの置き場所には、文章も、表もありません。

## 検討した選択肢

- **検索のときに、値を引く**: 全文検索のクエリの中で、チャンクを、文書と dispute に結合する。ベクトルの側は、これができません。だから、絞り込みの外のチャンクを返し、それが、その側から、合わせた結果に入ります。合わせたあとの一覧を絞り込むと、頼まれた数より少ないヒットしか残りません。1 つも残らないこともあります。
- **値を、チャンクの上と、ベクトルの隣に持つ。** こちらを採用しました。
- **値を、embedding にする文章の中に入れる。** 絞り込みが、類似度の問題になります。また、ラベルが変わるたびに、embedding を作り直すことになります。

## 決定

- **チャンクに、ラベルを 3 つ足します**: その dispute の理由コードと支払い方法、そして、その文書を受け取った日（migration 0017）。Indexer が、dispute と文書から埋めます。
- **同じ 3 つを、ベクトルの隣にも置きます。** それぞれに索引があります。日は、整数として保存します。日の範囲が、数の範囲になるようにするためです。
- **2 つの順位は、どちらも、同じ絞り込みの中で作ります。** そのあとで、合わせます。
- **ある項目での絞り込みは、その項目を持たないものを除きます。** ポリシーには、理由コードがありません。理由コード X で尋ねると、ポリシーは返りません。
- **ラベルは、チャンクのフィンガープリントの一部ではありません。** ラベルが変わり、文章が変わらないときは、行と点のラベルを付け替えるだけで、embedding は作り直しません。
- **絞り込みは、コパイロットの検索の tool と、コマンドラインに届きます。** 日は、`YYYY-MM-DD` で書きます。

## 確かめたこと（2026-12-15）

- 証拠のチャンクは、すべて、その dispute と文書の 3 つのラベルを持ちます。苦情は、日だけを持ちます。ポリシーは、何も持ちません。
- 絞り込みを、1 つずつと、全部一緒に。ベクトルの側ありと、キーワード検索だけで: どのヒットも、求めた値を持ちます。キーワードの順位も、ベクトルの順位も、それぞれ絞り込みの中にあります。本物のベクトル DB と、その索引でも、同じです。
- ポリシーが答える質問を、支払い方法や日で絞り込むと、ポリシーは返りません。
- Dispute の理由コードを変える: そのチャンクは、表の中と、ベクトルの隣で、ラベルが付け替わります。Embedder は呼ばれません。新しいコードで検索すると、見つかります。
- コパイロットの tool は、絞り込みをそのまま渡します。日付でない日は、そう伝える 1 文で、呼び出しを終わらせます。
- 本物のモデルで、1 回ずつ尋ねました（3 問、それぞれ 1 回の実行。繰り返しての計測ではない）:
  - "delivery proofs from UPI disputes received since 20 November 2026" は、`payment_method: upi, received_from: 2026-11-20` になった
  - "reason code C20 that were paid by card" は、`reason_code: C20, payment_method: card` になった
  - "received between 11 and 15 November 2026" は、`received_from: 2026-11-11, received_to: 2026-11-15` になった

  どの答えも、出典つきの発言が 4 つか 5 つ残りました。
- 開発用のデータで、indexer は、28,454 個のチャンクとその点のラベルを付け替え、embedding は 1 つも作りませんでした。ポリシーの 105 個のチャンクは、そのままでした。

## トレードオフ

- **苦情は、日でしか絞り込めません。** 苦情が、どの dispute や加盟店についてのものかは、ingestion のときに、項目として残していません。だから、付けるラベルがありません。
- **ポリシーには、ラベルが 1 つもありません。** 日もありません: ポリシーの文書には、受け取った日がないからです。
- **理由コードは、ネットワークごとのものです。** 絞り込みが一致させるのは、dispute に書かれたままのコードです。ネットワークをまたぐ分類ではありません。
- **ラベルは、写しです。** Dispute を訂正しても、ラベルが追いつくのは、すぐではなく、indexer の次の実行です。
- **アップロードされたファイルには、読んだ日がラベルとして付きます。** 次の全体の実行が、受け取った日に直すまでのあいだです。

## コードの場所

- [src/riskcopilot/db/migrations/0017_chunk_filters.sql](../../../src/riskcopilot/db/migrations/0017_chunk_filters.sql)
- [src/riskcopilot/retrieval/chunking.py](../../../src/riskcopilot/retrieval/chunking.py): `Chunk`。[indexer.py](../../../src/riskcopilot/retrieval/indexer.py): `sync_chunks`、`_relabel`
- [src/riskcopilot/retrieval/vectors.py](../../../src/riskcopilot/retrieval/vectors.py): `labels_of`、`relabel`、`search`。[search.py](../../../src/riskcopilot/retrieval/search.py): `FILTERS`、`Retriever.search`
- [src/riskcopilot/copilot/tools.py](../../../src/riskcopilot/copilot/tools.py): `search_knowledge`。[src/riskcopilot/retrieval/__main__.py](../../../src/riskcopilot/retrieval/__main__.py)
- [tests/retrieval/test_search.py](../../../tests/retrieval/test_search.py)、[tests/copilot/test_copilot.py](../../../tests/copilot/test_copilot.py)
