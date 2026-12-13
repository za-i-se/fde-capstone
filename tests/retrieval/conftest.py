"""Shared parts of the retrieval tests: a tiny embedder, an in-memory vector index, an indexed dataset.

検索のテストで共有する部品: 小さな embedding の部品、メモリ上のベクトルの索引、索引済みのデータセット。
"""

import math
import os
import re
import zlib
from dataclasses import dataclass

import psycopg
import pytest
from qdrant_client import QdrantClient

from riskcopilot.config import Settings
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.retrieval.embedding import FastEmbedder
from riskcopilot.retrieval.indexer import sync_chunks, sync_vectors
from riskcopilot.retrieval.vectors import VectorIndex
from riskcopilot.stream.memory import InMemoryBroker

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
TABLES = (
    "drafts, llm_calls, chunks, ring_transactions, ring_members, ring_links, rings, alerts, scores, cases, "
    "security_events, "
    "rejected_records, ingestion_runs, token_masks, documents, log_events, disputes, transactions, "
    "reason_codes, merchants, vault.entries"
)


class WordEmbedder:
    """A stand-in for the embedding model: texts that share words get vectors that point the same way.

    Each word adds 1 to one of 64 places chosen by a checksum of the word. It is instant and
    always gives the same vector, which is what a test needs. It knows nothing about meaning.

    embedding のモデルの代役: 同じ語を持つ文章は、同じ向きのベクトルになる。

    語ごとに、その語のチェックサムで決まる 64 か所のどれかに 1 を足す。一瞬で終わり、いつも同じベクトルを
    返す。テストに必要なのはそれだけ。意味は何も分からない。
    """

    name = "test-words"
    size = 64

    def embed(self, texts):
        """One vector of 64 numbers per text. / 文章1つにつき、64 個の数のベクトル1つ。"""
        vectors = []
        for text in texts:
            vector = [0.0] * self.size
            for word in re.findall(r"[a-z]+", text.lower()):
                vector[zlib.crc32(word.encode()) % self.size] += 1.0
            length = math.sqrt(sum(value * value for value in vector)) or 1.0
            vectors.append([value / length for value in vector])
        return vectors


@dataclass
class Indexed:
    """The indexed small dataset: connections, the vector index, the embedder and the first counts.

    索引済みの小さいデータセット: 接続、ベクトルの索引、embedding の部品、最初の件数。
    """

    owner: psycopg.Connection
    app: psycopg.Connection
    index: VectorIndex
    embedder: WordEmbedder
    chunk_counts: dict
    vector_counts: dict


@pytest.fixture
def word_embedder():
    """The stand-in embedder. / 代役の embedding の部品。"""
    return WordEmbedder()


@pytest.fixture
def memory_index():
    """An empty vector index in memory (the client's local mode; no server is needed).

    メモリ上の、空のベクトルの索引（クライアントのローカルモード。サーバーは要らない）。
    """
    return VectorIndex(QdrantClient(":memory:"), "chunks", WordEmbedder.name, WordEmbedder.size)


@pytest.fixture(scope="module")
def indexed(database, out):
    """The documents of the small dataset, ingested, chunked and indexed once for a test module.

    The indexing itself runs as the application role. Tests that change data do it on the owner
    connection and roll back.

    小さいデータセットの文書を、テストのモジュールごとに1回、取り込み、チャンクに切り、索引する。

    索引づくりそのものは、アプリ用の役割で動かす。データを変えるテストは、所有者の接続で行い、取り消す。
    """
    embedder = WordEmbedder()
    index = VectorIndex(QdrantClient(":memory:"), "chunks", embedder.name, embedder.size)
    with psycopg.connect(database["owner"]) as owner, psycopg.connect(database["app"]) as app:
        owner.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        owner.commit()
        broker = InMemoryBroker()
        tokenizer = Tokenizer(TOKEN_KEY)
        for source in SOURCES:
            if not source.name.startswith("transactions"):
                ingest_source(owner, source, out, tokenizer, VAULT_KEY, None, broker.producer())
        owner.commit()
        chunk_counts = sync_chunks(app)
        app.commit()
        vector_counts = sync_vectors(app, index, embedder)
        yield Indexed(owner, app, index, embedder, chunk_counts, vector_counts)
        owner.rollback()


@pytest.fixture(scope="session")
def real_embedder():
    """The real embedding model, or skip (fail when REQUIRE_VECTORS=1, as in CI).

    本物の embedding のモデル。使えなければ飛ばす（CI のように REQUIRE_VECTORS=1 なら、失敗にする）。
    """
    embedder = FastEmbedder(Settings().embedding_cache_dir)
    try:
        embedder.embed(["warm up"])
    except Exception:
        if os.environ.get("REQUIRE_VECTORS") == "1":
            raise
        pytest.skip("the embedding model is not available (it is downloaded on first use)")
    return embedder


@pytest.fixture(scope="session")
def qdrant_url():
    """The address of a reachable Qdrant server, or skip (fail when REQUIRE_VECTORS=1, as in CI).

    つながる Qdrant のサーバーのアドレス。つながらなければ飛ばす（CI のように REQUIRE_VECTORS=1 なら、
    失敗にする）。
    """
    url = Settings().qdrant_url
    try:
        QdrantClient(url=url, timeout=3, check_compatibility=False).get_collections()
    except Exception:
        if os.environ.get("REQUIRE_VECTORS") == "1":
            raise
        pytest.skip("no Qdrant reachable (start it with `make vectors`)")
    return url
