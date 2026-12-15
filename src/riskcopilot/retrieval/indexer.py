"""Building and repairing the two indexes: chunks in PostgreSQL, vectors in Qdrant.

    documents  --sync_chunks-->  chunks (text + full-text index)  --sync_vectors-->  Qdrant

Both steps compare what should be there with what is there and change only the difference, so
they can be run again at any time. That is also how the vector index is repaired after an
outage: run the same command, and whatever is missing, changed or left over is put right.

Before a chunk is stored, its text passes one more check for the shapes of sensitive data (card
numbers, email addresses, phone numbers, secrets). The text was protected at ingestion; this is
the last net. A chunk that fails is not indexed, and a security event says so.

2つの索引を作り、直す: PostgreSQL のチャンクと、Qdrant のベクトル。

どちらの段も、「あるべきもの」と「いまあるもの」を比べ、差だけを変える。だから、いつでもやり直せる。
ベクトルの索引を障害のあとで直すのも、同じやり方: 同じコマンドを動かせば、足りないもの、変わったもの、
余っているものが直る。

チャンクを保存する前に、その文章を、機密のデータの形（カード番号、メールアドレス、電話番号、
シークレット）がないか、もう一度調べる。文章は取り込みのときに保護してある。これは最後の網。
引っかかったチャンクは索引に入れず、セキュリティイベントを残す。
"""

import logging
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime

import psycopg
from psycopg.rows import dict_row

from riskcopilot.protection.text import remaining_shapes
from riskcopilot.retrieval.chunking import Chunk, chunks_of, for_embedding
from riskcopilot.retrieval.embedding import Embedder
from riskcopilot.retrieval.vectors import VectorIndex, labels_of

logger = logging.getLogger(__name__)

_COLUMNS = (
    "chunk_id", "doc_id", "position", "kind", "title", "section", "text", "dispute_id", "merchant_id",
    "declared_type", "audience", "reason_code", "payment_method", "document_date",
)  # fmt: skip
# The labels a search can be filtered by; they can change while the indexed text stays the same.
# 検索を絞り込める metadata。索引に入れた文章が同じままでも、変わることがある。
LABELS = ("reason_code", "payment_method", "document_date")
_UPSERT = """
INSERT INTO chunks (chunk_id, doc_id, position, kind, title, section, text, dispute_id, merchant_id,
                    declared_type, audience, reason_code, payment_method, document_date, content_hash)
VALUES (%(chunk_id)s, %(doc_id)s, %(position)s, %(kind)s, %(title)s, %(section)s, %(text)s, %(dispute_id)s,
        %(merchant_id)s, %(declared_type)s, %(audience)s, %(reason_code)s, %(payment_method)s,
        %(document_date)s, %(content_hash)s)
ON CONFLICT (chunk_id) DO UPDATE SET
    doc_id = EXCLUDED.doc_id, position = EXCLUDED.position, kind = EXCLUDED.kind, title = EXCLUDED.title,
    section = EXCLUDED.section, text = EXCLUDED.text, dispute_id = EXCLUDED.dispute_id,
    merchant_id = EXCLUDED.merchant_id, declared_type = EXCLUDED.declared_type,
    audience = EXCLUDED.audience, reason_code = EXCLUDED.reason_code,
    payment_method = EXCLUDED.payment_method, document_date = EXCLUDED.document_date,
    content_hash = EXCLUDED.content_hash
"""
# Everything that is cut into chunks: the ingested documents, and the investigation notes on cases.
# チャンクに切るものすべて: 取り込んだ文書と、ケースの調査メモ。
_DOCUMENTS = """
SELECT d.doc_id, d.kind, d.subject, d.body, d.dispute_id, d.merchant_id, d.declared_type, d.extraction,
       x.reason_code, x.payment_method, (d.received_at AT TIME ZONE 'UTC')::date AS document_date
FROM documents d LEFT JOIN disputes x USING (dispute_id)
UNION ALL
SELECT note_id, 'case_note', 'Investigation note on case ' || case_id, body, NULL, NULL, NULL, 'direct',
       NULL, NULL, (created_at AT TIME ZONE 'UTC')::date
FROM case_notes
ORDER BY doc_id
"""
_SELECT = """
SELECT chunk_id, doc_id, position, kind, title, section, text, dispute_id, merchant_id, declared_type,
       audience, reason_code, payment_method, document_date
FROM chunks WHERE chunk_id = ANY(%s) ORDER BY length(title) + length(text), chunk_id
"""


def looks_clean(chunk: Chunk) -> bool:
    """Whether a chunk shows no shape of sensitive data in its title, section or text.

    Example: text "call PHN_tlmtewnqolrgvxii" -> True; text "call +91 98765 43210" -> False.

    チャンクの題名・節の名前・本文に、機密のデータの形が見当たらないかどうか。
    """
    return not any(remaining_shapes(part) for part in (chunk.title, chunk.section, chunk.text))


def sync_chunks(connection: psycopg.Connection) -> dict[str, int]:
    """Bring the `chunks` table in line with the `documents` table.

    In: a connection (the application role is enough). Out: how many chunks were added, changed,
    relabelled (the same text with another reason code, payment method or date), left as they
    were, removed, and refused by the last check. The caller commits.

    `chunks` の表を、`documents` の表に合わせる。

    入力: 接続（アプリ用の役割で足りる）。出力: 足した数、変えた数、metadata だけ変えた数（文章は同じで、
    reason code・支払い方法・日付が違う）、そのままの数、消した数、最後の検査で断った数。
    確定は、呼び出し側が行う。
    """
    existing = {
        chunk_id: (fingerprint, labels)
        for chunk_id, fingerprint, *labels in connection.execute(
            "SELECT chunk_id, content_hash, reason_code, payment_method, document_date FROM chunks"
        )
    }
    counts = {"added": 0, "changed": 0, "relabelled": 0, "unchanged": 0, "removed": 0, "refused": 0}
    wanted, rows = set(), []
    with connection.cursor(row_factory=dict_row) as cursor:
        documents = cursor.execute(_DOCUMENTS).fetchall()
    for document in documents:
        for chunk in chunks_of(document):
            if not looks_clean(chunk):
                counts["refused"] += 1
                connection.execute(
                    "INSERT INTO security_events (kind, source, field_name, detail, record_ref) "
                    "VALUES ('leakage_blocked', 'retrieval_index', 'chunk', %s, %s)",
                    ("A shape of sensitive data was found; the chunk was not indexed.", chunk.chunk_id),
                )
                continue
            wanted.add(chunk.chunk_id)
            before = existing.get(chunk.chunk_id)
            labels = [getattr(chunk, name) for name in LABELS]
            if before == (chunk.content_hash, labels):
                counts["unchanged"] += 1
                continue
            if before is None:
                counts["added"] += 1
            else:
                counts["changed" if before[0] != chunk.content_hash else "relabelled"] += 1
            rows.append(
                {name: getattr(chunk, name) for name in _COLUMNS} | {"content_hash": chunk.content_hash}
            )
    with connection.cursor() as cursor:
        cursor.executemany(_UPSERT, rows)
    stale = [chunk_id for chunk_id in existing if chunk_id not in wanted]
    connection.execute("DELETE FROM chunks WHERE chunk_id = ANY(%s)", (stale,))
    counts["removed"] = len(stale)
    return counts


def index_document(connection: psycopg.Connection, document: Mapping) -> int:
    """Cut one document into chunks and store them at once, without waiting for the next full run.

    It makes a text written just now (an investigation note) findable by keyword search at once.
    Its vectors follow with the next `sync_vectors`. The same last check applies as in a full run.
    Out: how many chunks were stored.

    文書1件をチャンクに切り、次の全体の実行を待たずに、すぐ保存する。

    いま書かれた文章（調査メモ）が、キーワード検索ですぐ見つかるようになる。ベクトルは、次の `sync_vectors` で
    追いつく。最後の検査は、全体の実行のときと同じ。出力: 保存したチャンクの数。
    """
    labelled = dict(document)
    if labelled.get("dispute_id") and "reason_code" not in labelled:
        found = connection.execute(
            "SELECT reason_code, payment_method FROM disputes WHERE dispute_id = %s",
            (labelled["dispute_id"],),
        ).fetchone()
        if found:
            labelled["reason_code"], labelled["payment_method"] = found
    labelled.setdefault("document_date", datetime.now(UTC).date())
    chunks = [chunk for chunk in chunks_of(labelled) if looks_clean(chunk)]
    rows = [
        {name: getattr(chunk, name) for name in _COLUMNS} | {"content_hash": chunk.content_hash}
        for chunk in chunks
    ]
    with connection.cursor() as cursor:
        cursor.executemany(_UPSERT, rows)
    return len(rows)


def _batches(items: list, size: int) -> Iterator[list]:
    """Cut a list into pieces of at most `size` items. / リストを、`size` 個以内のかたまりに切る。"""
    for start in range(0, len(items), size):
        yield items[start : start + size]


def sync_vectors(
    connection: psycopg.Connection, index: VectorIndex, embedder: Embedder, batch: int = 256
) -> dict[str, int]:
    """Bring the vector index in line with the `chunks` table.

    Chunks that are missing from the index, or were indexed from an older text or another model,
    are embedded and written. Points whose chunk no longer exists are removed.
    Out: how many were written, left as they were and removed.

    ベクトルの索引を、`chunks` の表に合わせる。

    索引にないチャンクと、古い文章や別のモデルから索引されたチャンクを、ベクトルにして書く。
    チャンクがもうない点は、消す。出力: 書いた数、そのままの数、消した数。
    """
    index.ensure()
    indexed = index.stored()
    # Shortest first: texts of similar length share a batch, and the model wastes no work on padding.
    # 短い順に並べる: 長さの近い文章が同じかたまりに入り、モデルが詰め物に無駄な計算をしない。
    wanted = dict(
        connection.execute(
            "SELECT chunk_id, content_hash FROM chunks ORDER BY length(title) + length(text), chunk_id"
        ).fetchall()
    )
    todo = [chunk_id for chunk_id, fingerprint in wanted.items() if indexed.get(chunk_id) != fingerprint]
    stale = [chunk_id for chunk_id in indexed if chunk_id not in wanted]
    index.delete(stale)
    relabelled = _relabel(connection, index, set(todo))
    done = 0
    for chunk_ids in _batches(todo, batch):
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(_SELECT, (chunk_ids,)).fetchall()
        chunks = [Chunk(**row) for row in rows]
        vectors = embedder.embed([for_embedding(chunk.title, chunk.section, chunk.text) for chunk in chunks])
        index.upsert(chunks, vectors)
        done += len(chunks)
        logger.info("indexed %s of %s chunks", done, len(todo))
    return {
        "written": len(todo),
        "relabelled": relabelled,
        "unchanged": len(wanted) - len(todo) - relabelled,
        "removed": len(stale),
    }


def _relabel(connection: psycopg.Connection, index: VectorIndex, rewritten: set[str]) -> int:
    """Give the points whose text is unchanged the labels their chunks have now. Out: how many.

    A label (reason code, payment method, date) is not part of the vector, so a point whose
    label changed is not embedded again: only what lies beside its vector is replaced.
    `rewritten` are the chunks that are written anew anyway and need nothing here.

    文章が変わっていない点に、チャンクがいま持っている metadata を付け直す。出力: 付け直した数。

    metadata（reason code、支払い方法、日付）は、ベクトルの一部ではない。だから、metadata が変わった点は、
    ベクトルを作り直さない: ベクトルの隣に置いてあるものだけを置き換える。
    `rewritten` は、どのみち書き直すチャンクで、ここでは何もしなくてよい。
    """
    on_points = index.labels()
    groups: dict[tuple, list[str]] = {}
    for chunk_id, *labels in connection.execute(
        "SELECT chunk_id, reason_code, payment_method, document_date FROM chunks"
    ):
        wanted = labels_of(*labels)
        if chunk_id in on_points and chunk_id not in rewritten and on_points[chunk_id] != wanted:
            groups.setdefault(tuple(wanted.items()), []).append(chunk_id)
    for wanted, chunk_ids in groups.items():
        index.relabel(chunk_ids, dict(wanted))
    return sum(len(chunk_ids) for chunk_ids in groups.values())


def status(connection: psycopg.Connection, index: VectorIndex) -> dict:
    """Compare the two indexes: how many chunks exist, how many are in the vector index, and the gap.

    2つの索引を比べる: チャンクの数、ベクトルの索引に入っている数、その差。
    """
    wanted = dict(connection.execute("SELECT chunk_id, content_hash FROM chunks").fetchall())
    try:
        indexed = index.stored() if index.client.collection_exists(index.collection) else {}
    except Exception as error:
        return {"chunks": len(wanted), "vector_index": "unavailable", "reason": type(error).__name__}
    missing = sum(1 for chunk_id, fingerprint in wanted.items() if indexed.get(chunk_id) != fingerprint)
    left_over = sum(1 for chunk_id in indexed if chunk_id not in wanted)
    return {
        "chunks": len(wanted),
        "vector_index": len(indexed),
        "missing_or_out_of_date": missing,
        "left_over": left_over,
        "in_sync": missing == 0 and left_over == 0,
    }
