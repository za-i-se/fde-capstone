"""The vector index in Qdrant: vectors and IDs, no text.

Each chunk becomes one point: its vector, and a small payload with the chunk's ID, the fields a
search filters on (kind, audience, dispute, merchant) and the fingerprint of what was embedded.
The text itself stays in PostgreSQL and is read from there by chunk ID. So even a full copy of
this index holds no sentence of any document.

This is the only module that imports qdrant_client.

Qdrant の中のベクトルの索引: ベクトルと ID だけで、文章は入れない。

チャンク1つが、点1つになる: ベクトルと、小さな付属の情報（チャンクの ID、検索が絞り込みに使う項目
（種類、見てよい範囲、異議、加盟店）、ベクトルにしたものの指紋）。文章そのものは PostgreSQL に置いたままで、
チャンクの ID で引く。だから、この索引をまるごと写しても、文書の文は1つも入っていない。

qdrant_client を import するのは、このモジュールだけ。
"""

import re
import uuid
from collections.abc import Iterator, Sequence
from datetime import date

from qdrant_client import QdrantClient, models

from riskcopilot.retrieval.chunking import Chunk

# Seconds to wait for Qdrant before search gives up on it and answers from keyword search.
# Qdrant を待つ秒数。これを過ぎたら、検索は Qdrant をあきらめ、キーワード検索で答える。
TIMEOUT_SECONDS = 2
FILTER_FIELDS = ("kind", "audience", "dispute_id", "merchant_id", "reason_code", "payment_method")
# The day a document was received, as a whole number (the date's ordinal), so that a range of days
# is a range of numbers.
# 文書を受け取った日を、整数（日付の通し番号）で持つ。日の範囲が、数の範囲になる。
DAY_FIELD = "document_day"


def labels_of(reason_code: str | None, payment_method: str | None, document_date: date | None) -> dict:
    """The labels of a chunk as they lie beside its vector.

    Example: ("10.4", "card", date(2026, 11, 30)) -> {"reason_code": "10.4", "payment_method": "card",
    "document_day": 739950}. A label that is not known is None.

    チャンクの metadata を、ベクトルの隣に置く形にする。分からない metadata は None。
    """
    return {
        "reason_code": reason_code,
        "payment_method": payment_method,
        DAY_FIELD: document_date.toordinal() if document_date else None,
    }


_NAMESPACE = uuid.UUID("6f1f3c5e-8a57-4d0c-9b53-1d0a5b6f2c11")
_DIGIT_RUN = re.compile(r"\d(?:-?\d){12,}")


def point_id(chunk_id: str) -> str:
    """The Qdrant ID of a chunk. Qdrant accepts only numbers and UUIDs, so the ID is derived.

    The same chunk ID always gives the same point ID, which makes writing a chunk twice harmless.
    About one UUID in thirty holds a run of 13 or more digits, which a scan of the index could
    take for a card number. Such a candidate is skipped and the next one is tried.

    チャンクの、Qdrant での ID。Qdrant は数字と UUID しか受け付けないので、ID から作る。

    同じチャンクの ID からは、いつも同じ点の ID ができる。同じチャンクを2回書いても害がない。
    UUID のおよそ 30 個に1個には、13 桁以上の数字の並びが入り、索引を走査したときにカード番号と
    見まちがえられうる。そういう候補は飛ばし、次の候補を試す。
    """
    attempt = 0
    while True:
        candidate = str(uuid.uuid5(_NAMESPACE, f"{chunk_id}|{attempt}"))
        if not _DIGIT_RUN.search(candidate):
            return candidate
        attempt += 1


def connect(url: str) -> QdrantClient:
    """A client for the Qdrant server at `url`. Nothing is sent until the first call.

    `url` にある Qdrant のサーバーへのクライアント。最初に呼ぶまで、何も送らない。
    """
    return QdrantClient(url=url, timeout=TIMEOUT_SECONDS, check_compatibility=False)


class VectorIndex:
    """One collection of chunk vectors, made for one embedding model.

    `model` is stored with every point. Vectors of two models cannot be compared, so a point
    written by another model counts as out of date and is written again.

    チャンクのベクトルのコレクション1つ。embedding のモデル1つのために作る。

    `model` は、すべての点に一緒に保存する。2つのモデルのベクトルは比べられないので、別のモデルが
    書いた点は「古い」とみなし、書き直す。
    """

    def __init__(self, client: QdrantClient, collection: str, model: str, size: int) -> None:
        """Remember the client, the collection name and the embedding model. Nothing is created yet.

        クライアント、コレクションの名前、embedding のモデルを覚える。まだ何も作らない。
        """
        self.client = client
        self.collection = collection
        self.model = model
        self.size = size

    def ensure(self) -> None:
        """Create the collection and its filter indexes if they do not exist.

        コレクションと、絞り込み用の索引を、なければ作る。
        """
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                self.collection,
                vectors_config=models.VectorParams(size=self.size, distance=models.Distance.COSINE),
            )
        # Also for a collection made before a filter was added: an index that exists is left as it is.
        # 絞り込みを足す前に作ったコレクションにも行う: すでにある索引は、そのままになる。
        indexed = self.client.get_collection(self.collection).payload_schema
        for name in FILTER_FIELDS:
            if name not in indexed:
                self.client.create_payload_index(self.collection, name, models.PayloadSchemaType.KEYWORD)
        if DAY_FIELD not in indexed:
            self.client.create_payload_index(self.collection, DAY_FIELD, models.PayloadSchemaType.INTEGER)

    def drop(self) -> None:
        """Delete the collection with everything in it. / コレクションを、中身ごと消す。"""
        self.client.delete_collection(self.collection)

    def payloads(self) -> Iterator[dict]:
        """Every payload stored in the collection. Used to reconcile, and by the leak tests.

        コレクションに保存されている付属の情報を、すべて返す。突き合わせと、漏えいのテストで使う。
        """
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=1000, offset=offset, with_payload=True, with_vectors=False
            )
            yield from (point.payload for point in points)
            if offset is None:
                return

    def stored(self) -> dict[str, str]:
        """What is indexed now: chunk ID -> fingerprint, for the points written with this model.

        いま索引に入っているもの: チャンクの ID → 指紋。このモデルで書いた点だけ。
        """
        return {
            payload["chunk_id"]: payload["content_hash"]
            for payload in self.payloads()
            if payload.get("model") == self.model
        }

    def upsert(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]) -> None:
        """Write chunks with their vectors. A chunk that is already there is replaced.

        チャンクを、ベクトルと一緒に書く。すでにあるチャンクは、置き換える。
        """
        points = [
            models.PointStruct(
                id=point_id(chunk.chunk_id),
                vector=list(vector),
                payload={
                    "chunk_id": chunk.chunk_id,
                    "doc_id": chunk.doc_id,
                    "kind": chunk.kind,
                    "audience": chunk.audience,
                    "dispute_id": chunk.dispute_id,
                    "merchant_id": chunk.merchant_id,
                    **labels_of(chunk.reason_code, chunk.payment_method, chunk.document_date),
                    "content_hash": chunk.content_hash,
                    "model": self.model,
                },
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        self.client.upsert(self.collection, points=points, wait=True)

    def labels(self) -> dict[str, dict]:
        """The labels on every point of this model: chunk ID to {reason_code, payment_method, document_day}.

        このモデルのすべての点に付いている metadata: チャンクの ID から、metadata の辞書へ。
        """
        return {
            payload["chunk_id"]: {
                name: payload.get(name) for name in ("reason_code", "payment_method", DAY_FIELD)
            }
            for payload in self.payloads()
            if payload.get("model") == self.model
        }

    def relabel(self, chunk_ids: Sequence[str], labels: dict) -> None:
        """Replace the labels of these points; their vectors and the rest beside them stay.

        これらの点の metadata を置き換える。ベクトルと、隣にあるほかのものは、そのまま。
        """
        ids = [point_id(chunk_id) for chunk_id in chunk_ids]
        for start in range(0, len(ids), 500):
            self.client.set_payload(
                self.collection, payload=labels, points=ids[start : start + 500], wait=True
            )

    def delete(self, chunk_ids: Sequence[str]) -> None:
        """Remove the points of these chunks. / これらのチャンクの点を消す。"""
        if chunk_ids:
            ids = [point_id(chunk_id) for chunk_id in chunk_ids]
            self.client.delete(self.collection, points_selector=models.PointIdsList(points=ids), wait=True)

    def search(
        self,
        vector: Sequence[float],
        *,
        audiences: Sequence[str],
        kinds: Sequence[str] | None = None,
        dispute_id: str | None = None,
        merchant_id: str | None = None,
        reason_code: str | None = None,
        payment_method: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 30,
    ) -> list[str]:
        """The IDs of the chunks nearest to `vector`, nearest first, within the given filters.

        The audience filter is not optional: a point outside `audiences` is never returned.
        A filter by a field leaves out the points that do not have that field.

        `vector` に近いチャンクの ID を、近い順に返す。指定した絞り込みの中で探す。

        見てよい範囲での絞り込みは、省略できない: `audiences` の外の点は、決して返らない。
        ある項目で絞り込むと、その項目を持たない点は外れる。
        """
        any_of = models.MatchAny
        must = [models.FieldCondition(key="audience", match=any_of(any=list(audiences)))]
        if kinds:
            must.append(models.FieldCondition(key="kind", match=any_of(any=list(kinds))))
        exact = (
            ("dispute_id", dispute_id),
            ("merchant_id", merchant_id),
            ("reason_code", reason_code),
            ("payment_method", payment_method),
        )
        for key, value in exact:
            if value:
                must.append(models.FieldCondition(key=key, match=models.MatchValue(value=value)))
        if date_from or date_to:
            days = models.Range(
                gte=date_from.toordinal() if date_from else None, lte=date_to.toordinal() if date_to else None
            )
            must.append(models.FieldCondition(key=DAY_FIELD, range=days))
        found = self.client.query_points(
            self.collection,
            query=list(vector),
            query_filter=models.Filter(must=must),
            limit=limit,
            with_payload=["chunk_id"],
        )
        return [point.payload["chunk_id"] for point in found.points]
