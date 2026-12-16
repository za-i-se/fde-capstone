"""The source files an administrator handed over in the console, read by the intake.

    a file waits as "received" -> seen before (same SHA-256 taken in)? -> the receiving desk
    inspects it and takes in what passed (ADR 0037) -> transactions are scored at once, here,
    through an in-memory stream -> the outcome is written on the file's row -> the file is deleted

Scoring here, not through the event stream, is what lets the same code run where there is no
broker and no worker (staging): a handed-over file gets its scores and alerts in the same round.

管理者がコンソールから渡したソースのファイルを、intake が読む。

ここで scoring するのは、イベントストリームを通さないため。ブローカーもワーカーもない場所（staging）でも、
同じコードで動き、渡したファイルの scoring と alert が、同じ回のうちに出る。
"""

import hashlib
import logging
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from riskcopilot.access import audit
from riskcopilot.access.source_files import path_name
from riskcopilot.correlation.store import correlate
from riskcopilot.ingestion.runner import SOURCES, IngestionAborted, RunReport, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.tokens import Kind
from riskcopilot.receiving import shape
from riskcopilot.receiving.__main__ import HELD, REFUSED, Received, known_ids, receive_file, write_files
from riskcopilot.retrieval import indexer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

logger = logging.getLogger("riskcopilot.receiving")
ACTOR = "intake"
BY_NAME = {source.name: source for source in SOURCES}
AT_ONCE = 10
# Sources whose documents the copilot searches: they go into the search index at once.
# copilot が検索する文書のソース: すぐに検索の索引に入れる。
DOCUMENTS = (shape.COMPLAINTS, shape.COMPLAINTS_EML, shape.POLICIES)


def summary(result: Received) -> dict:
    """What the console shows of one file: outcome, counts and the kinds of findings, never a value.

    コンソールに出す、ファイル1つのこと: 結果、数、見つかったものの種類。値は出さない。
    """
    inspection = result.inspection or {}
    findings = {
        level: {code: found["count"] for code, found in (inspection.get(level) or {}).items()}
        for level in ("stopped", "protected", "suspected")
    }
    return {
        "name": result.name, "outcome": result.outcome, "why": result.why, "source": result.source,
        "kind": inspection.get("kind"), "rows": inspection.get("rows", 0),
        "rows_suspected_of_fraud": inspection.get("rows_suspected_of_fraud", 0),
        "handed_on": result.handed_on, "already_known": result.already_known,
        "left_out": result.left_out, "ingestion": result.ingestion, "findings": findings,
    }  # fmt: skip


def status_of(results: list[Received]) -> str:
    """The file's status from its results: refused, held (nothing taken in) or taken in.

    結果から決める、ファイルの状態: 断った、保留（何も取り込まない）、取り込んだ。
    """
    outcomes = {result.outcome for result in results}
    if REFUSED in outcomes:
        return "refused"
    return "held" if outcomes <= {HELD} else "taken_in"


def take_in_source_files(
    connection: psycopg.Connection,
    inbox: Path,
    tokenizer: Tokenizer,
    vault_key: bytes,
    detector,
    score_conninfo: str,
    index=None,
    embedder=None,
) -> Counter:
    """Read the source files that wait, oldest first, at most ten a round. Out: counts by status.

    `connection` is the database owner's (ingestion writes what the API may not); scoring runs on
    `score_conninfo`, the application role, as the worker does.

    待っているソースのファイルを、古い順に、1回に10件まで読む。出力: 状態ごとの数。
    `connection` はデータベースの持ち主のもの（取り込みは、API が書けないものを書く）。scoring は、
    ワーカーと同じく、アプリ用の役割の `score_conninfo` で動かす。
    """
    counts: Counter = Counter()
    waiting = connection.execute(
        "SELECT file_id, name, sha256 FROM source_files WHERE status = 'received' "
        "ORDER BY received_at LIMIT %s",
        (AT_ONCE,),
    ).fetchall()
    connection.commit()
    for file_id, name, digest in waiting:
        path = inbox / path_name(file_id, name)
        before = connection.execute(
            "SELECT name FROM source_files WHERE sha256 = %s AND status = 'taken_in' AND file_id <> %s "
            "LIMIT 1",
            (digest, file_id),
        ).fetchone()
        if not path.exists():
            status, result = "failed", {"why": "The file is not in the inbox."}
        elif before:
            status, result = "seen_before", {"why": f"The same content was taken in as {before[0]}."}
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            status, result = "failed", {"why": "The file in the inbox is not the one that was received."}
        else:
            try:
                status, result = _read(
                    connection, path, name, tokenizer, vault_key, detector, score_conninfo, index, embedder
                )
            except Exception as error:  # noqa: BLE001 - whatever a hostile file makes a reader raise
                # One file must not stop the intake: the files after it, and every merchant's
                # evidence, wait for the same process, in clear, in the inbox (finding 2).
                # ファイル1つで intake を止めてはいけない: そのあとのファイルも、加盟店の証拠も、
                # 同じプロセスを、平文のまま、受け取り箱で待っている（指摘 2）。
                connection.rollback()
                logger.warning("source file %s could not be read (%s)", file_id, type(error).__name__)
                status, result = "failed", {"why": f"The file could not be read ({type(error).__name__})."}
        connection.execute(
            "UPDATE source_files SET status = %s, result = %s, finished_at = now() WHERE file_id = %s",
            (status, Jsonb(result), file_id),
        )
        audit.append(
            connection, ACTOR, "source_file_read", resource=f"source_file:{file_id}",
            detail={"status": status, "scoring": result.get("scoring"), "search": result.get("search")},
        )  # fmt: skip
        connection.commit()
        path.unlink(missing_ok=True)
        logger.info("source file %s: %s", file_id, status)
        counts[status] += 1
    return counts


def _read(
    connection: psycopg.Connection,
    path: Path,
    name: str,
    tokenizer: Tokenizer,
    vault_key: bytes,
    detector,
    score_conninfo: str,
    index,
    embedder,
) -> tuple[str, dict]:
    """Inspect one waiting file, take in what passes, score and index it. Out: (status, result).

    待っているファイル1つを検査し、通ったものを取り込み、scoring と索引づくりをする。出力: (状態, 結果)。
    """
    broker = InMemoryBroker()
    results = receive_file(
        path,
        known=lambda source, ids: known_ids(connection, source, ids),
        holder_of=lambda card: "CARD-" + tokenizer.token(Kind.PAN, card)[-16:],
        admit=_admit(connection, tokenizer, vault_key, detector, broker),
        now=datetime.now(UTC),
    )
    connection.commit()
    # Shown under the name it was handed over with, not the inbox's.
    # 受け取り箱の名前でなく、渡された名前で見せる。
    result: dict = {
        "files": [summary(found) | {"name": found.name.replace(path.name, name)} for found in results]
    }
    if any(found.source == shape.TRANSACTIONS and found.handed_on for found in results):
        result["scoring"] = _score(broker, score_conninfo)
    if any(found.source in DOCUMENTS and found.handed_on for found in results):
        result["search"] = _index(connection, index, embedder)
    return status_of(results), result


def _admit(connection: psycopg.Connection, tokenizer: Tokenizer, vault_key: bytes, detector, broker):
    """The function that runs ingestion on a shaped file, publishing to the in-memory stream.

    形をそろえたファイルに取り込みを動かす関数。メモリの中のストリームに出す。
    """

    def admit(shaped: shape.Shaped) -> RunReport:
        """Ingest one shaped file from a private folder that is removed afterwards.

        形をそろえたファイルを1つ、あとで消す非公開のフォルダーから取り込む。
        """
        with tempfile.TemporaryDirectory() as folder:
            write_files(Path(folder), shaped)
            try:
                return ingest_source(
                    connection, BY_NAME[shaped.source], Path(folder), tokenizer, vault_key, detector,
                    broker.producer(),
                )  # fmt: skip
            except IngestionAborted:
                connection.rollback()
                return RunReport(shaped.source, uuid.UUID(int=0), rejected=len(shaped.ids), status="failed")

    return admit


def _score(broker: InMemoryBroker, conninfo: str) -> dict:
    """Score what the file published, store it and raise the alerts. Out: the worker's counts.

    ファイルが出したものを scoring し、保存し、alert を出す。出力: ワーカーの数。
    """
    with psycopg.connect(conninfo) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        worked = run(
            broker.consumer(TRANSACTIONS_TOPIC, GROUP), broker.producer(), app,
            until_idle=0, poll_seconds=0, scorer=Scorer(LinearModel.load(), state), after_alerts=correlate,
        )  # fmt: skip
    return {"stored": worked.stored, "alerts": worked.alerts, "dead_letters": worked.dead_letters}


def _index(connection: psycopg.Connection, index, embedder) -> dict:
    """Put new complaints and policies into the search index. Out: chunks added, and whether vectors were.

    Keyword search has them at once; without the vector database, `make index` adds the vectors later.

    新しい苦情とポリシーを、検索の索引に入れる。出力: 足したチャンクの数と、ベクトルも入れたか。
    キーワード検索には、すぐに入る。ベクトルのデータベースがなければ、あとで `make index` が足す。
    """
    added = indexer.sync_chunks(connection)
    connection.commit()
    vectors = False
    if index is not None and embedder is not None:
        try:
            indexer.sync_vectors(connection, index, embedder)
            connection.commit()
            vectors = True
        except Exception as error:  # noqa: BLE001 - keyword search has them; `make index` repairs
            connection.rollback()
            logger.warning("vector index not updated (%s); run `make index` later", type(error).__name__)
    return {"chunks_added": added.get("added", 0), "vectors": vectors}
