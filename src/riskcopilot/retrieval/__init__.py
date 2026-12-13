"""Retrieval: finding the passages that an answer should rest on.

Stored documents are cut into chunks, the chunks are indexed twice (full-text in PostgreSQL,
vectors in Qdrant), and a search asks both and merges the two rankings. When the vector side is
unavailable, search answers from the full-text index alone and says so.

Everything indexed is protected text. No language model that generates text is involved; the
embedding model runs on this machine.

検索: 答えの根拠にする箇所を見つける。

保存した文書をチャンクに切り、チャンクを2通りに索引する（PostgreSQL の全文検索と、Qdrant のベクトル）。
検索は両方に尋ね、2つの順位を1つに合わせる。ベクトルの側が使えないときは、全文検索だけで答え、
そのことを明示する。

索引に入れるのは、保護した文章だけ。文章を生成する言語モデルは関わらない。embedding のモデルは、
このマシンの上で動く。
"""
