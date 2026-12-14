"""Run ingestion: for each source file, read, protect, map, store and keep a record of the run.

    uv run python -m riskcopilot.ingestion --data data/generated

For one file the steps are:

  1. a row is written to `ingestion_runs` (file name, hash, status "running");
  2. every record goes through the clear zone (parse, protect, map to a common model) and is then
     stored; all of this happens in one database transaction per file;
  3. a record that fails is noted in `rejected_records` (position and kind of error only) and the
     file goes on; a field without a protection rule stops the file and nothing of it is kept;
  4. the run row gets the counts: read, inserted, updated, duplicates, rejected, and the events.

Running the same file again is safe: every record is found by its ID and counted as a duplicate.

Transactions take another road. They are not written to the database here: the protected events
are published to the event stream, and the worker stores them (design principle: one writer per
stage). Their vault entries and masks are committed first and the events are published after, so
an event on the stream never refers to a token the database does not know. Publishing a file again
puts its events on the stream again; the worker recognises them by their ID.

取り込みを実行する: ソースのファイルごとに、読み、保護し、型に詰め、保存し、実行の記録を残す。

ファイル1つについての手順:

  1. `ingestion_runs` に1行書く（ファイル名、ハッシュ、状態 "running"）
  2. レコードを1件ずつ平文の範囲に通し（解析、保護、共通の型への詰め替え）、そのあと保存する。
     ここまでを、ファイルごとに1つのデータベースのトランザクションで行う
  3. 失敗したレコードは `rejected_records` に記録し（位置とエラーの種類だけ）、ファイルは先へ進む。
     保護の規則のない項目があれば、そのファイルを止め、そのファイルのものは何も残さない
  4. 実行の行に件数を書く: 読んだ数、入った数、更新した数、重複、落ちた数、イベント

同じファイルをもう一度流しても安全: どのレコードも ID で見つかり、重複として数えられる。

取引は別の道を通る。ここではデータベースに書かず、保護したイベントをイベントストリームに出し、
ワーカーがそれを保存する（設計の原則: 段ごとに書く場所は1つ）。先に保管庫のエントリとマスクを確定し、
そのあとでイベントを出す。だから、ストリーム上のイベントが、データベースの知らないトークンを指す
ことはない。同じファイルをもう一度出すと、イベントはもう一度ストリームに載る。
ワーカーは、それを ID で見分ける。
"""

import hashlib
import json
import logging
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import psycopg

from riskcopilot import tracing
from riskcopilot.db.repository import store
from riskcopilot.db.vault_pg import MaskStore, PostgresVault
from riskcopilot.ingestion.clear_zone import IngestionError, in_clear_zone
from riskcopilot.ingestion.mapping import (
    to_complaint,
    to_dispute_a,
    to_dispute_b,
    to_evidence,
    to_log_event,
    to_merchant,
    to_policy,
    to_reason_code,
    to_transaction_from_csv,
    to_transaction_from_stream,
)
from riskcopilot.ingestion.readers import (
    CsvReader,
    EmlFolderReader,
    EvidenceReader,
    JsonLinesReader,
    PolicyReader,
    XmlReader,
)
from riskcopilot.models import Model
from riskcopilot.protection import Detector, Protector, TextProtector, Tokenizer, UnprotectedFieldError
from riskcopilot.protection.records import sensitive_values
from riskcopilot.stream import TRANSACTIONS_TOPIC, Producer

logger = logging.getLogger(__name__)
# Events that are kept one by one. All others (a CVV removed from every card payment) are counted.
# 1件ずつ残すイベント。それ以外（カードの支払いのたびに取り除く CVV など）は、件数だけを残す。
KEPT_EVENTS = {
    "secret_removed",
    "card_number_in_text",
    "unknown_instrument_removed",
    "unreadable_values_removed",
}


@dataclass(frozen=True)
class Source:
    """One raw source: where it is, how to read it, which rules protect it and which model it becomes.

    生のソース1つ: どこにあり、どう読み、どの規則で保護し、どの型になるか。
    """

    name: str
    path: str
    reader: object
    rules: str
    to_model: Callable[[dict], Model]
    # Where the models go: straight to the database, or to the event stream (transactions).
    # 型の行き先: データベースに直接か、イベントストリーム（取引）か。
    sink: str = "database"
    # Whether the language model looks for names in this source's text. Not for our own policies:
    # they hold no customer data, and a model would take department names for people.
    # このソースの文章の中の氏名を、言語モデルで探すかどうか。自社のポリシーでは探さない。
    # 顧客のデータを含まず、モデルが部署の名前を人の名前と取り違えるため。
    name_model: bool = True
    # Whether a record belongs to a dispute whose account holder is already known (see `_protect`).
    # レコードが、口座の名義がすでに分かっている異議に属するかどうか（`_protect` を参照）。
    of_dispute: bool = False


SOURCES = [
    Source("merchants", "reference/merchants.csv", CsvReader(), "merchants", to_merchant),
    Source("reason_codes", "reference/reason_codes.csv", CsvReader(), "reason_codes", to_reason_code),
    Source(
        "chargebacks_network_a",
        "chargebacks_network_a.csv",
        CsvReader(),
        "chargebacks_network_a",
        to_dispute_a,
    ),
    Source(
        "chargebacks_network_b",
        "chargebacks_network_b.xml",
        XmlReader(),
        "chargebacks_network_b",
        to_dispute_b,
    ),
    Source(
        "device_gateway_logs",
        "device_gateway_logs.jsonl",
        JsonLinesReader(),
        "device_gateway_logs",
        to_log_event,
    ),
    Source(
        "complaints_text",
        "complaints/complaints_text.jsonl",
        JsonLinesReader(),
        "complaints_text",
        to_complaint,
    ),
    Source("complaints_eml", "complaints/eml", EmlFolderReader(), "complaints_text", to_complaint),
    Source("evidence", "evidence", EvidenceReader(), "evidence", to_evidence, of_dispute=True),
    Source("policies", "policies", PolicyReader(), "policies", to_policy, name_model=False),
    Source(
        "transactions_csv",
        "transactions.csv",
        CsvReader(),
        "transactions_csv",
        to_transaction_from_csv,
        "stream",
    ),
    Source(
        "transactions_stream",
        "transactions_stream.jsonl",
        JsonLinesReader(),
        "transactions_stream",
        to_transaction_from_stream,
        "stream",
    ),
]


class IngestionAborted(Exception):
    """A file was stopped and nothing of it was kept. The message names the reason, never a value.

    ファイルの取り込みを止め、そのファイルのものは何も残さなかった。メッセージには理由だけが入り、値は入らない。
    """


@dataclass
class RunReport:
    """The counts of one run, as written to `ingestion_runs`.

    実行1回ぶんの件数。`ingestion_runs` に書くものと同じ。
    """

    source: str
    run_id: uuid.UUID
    read: int = 0
    inserted: int = 0
    updated: int = 0
    duplicates: int = 0
    rejected: int = 0
    status: str = "completed"


def file_sha256(path: Path) -> str:
    """The SHA-256 of a file, or of a folder's files in name order.

    ファイルの SHA-256。フォルダなら、その中のファイルを名前の順に読んだ SHA-256。
    """
    digest = hashlib.sha256()
    for part in sorted(path.iterdir()) if path.is_dir() else [path]:
        digest.update(part.read_bytes())
    return digest.hexdigest()


def ingest_source(
    connection: psycopg.Connection,
    source: Source,
    data: Path,
    tokenizer: Tokenizer,
    vault_key: bytes,
    detector: Detector | None,
    producer: Producer | None = None,
) -> RunReport:
    """Ingest one source file and return its counts.

    In: an owner-role connection, the source, the data folder, the tokenizer, the vault key, an
    optional name detector and, for a source whose sink is the stream, a producer.
    Out: a `RunReport` (for a stream source, `inserted` counts the events published). Raises
    `IngestionAborted` when the file had to be stopped; its run row is then marked "failed" and
    none of its records is kept or published.

    ソースのファイル1つを取り込み、件数を返す。

    入力: 持ち主の役割の接続、ソース、データのフォルダ、トークンを作る部品、保管庫の鍵、
    氏名の検出の部品（省略できる）。行き先がストリームのソースでは、producer も渡す。
    出力: `RunReport`（ストリームのソースでは、`inserted` は出したイベントの数）。ファイルを止めなければ
    ならなかったときは `IngestionAborted` を出す。そのとき実行の行は "failed" になり、
    そのファイルのレコードは1件も残らず、1件も出されない。
    """
    if source.sink == "stream" and producer is None:
        raise IngestionAborted(f"{source.name} needs the event stream")
    path = data / source.path
    report = RunReport(source.name, uuid.uuid4())
    connection.execute(
        "INSERT INTO ingestion_runs (run_id, source, file_name, file_sha256, status) "
        "VALUES (%s, %s, %s, %s, 'running')",
        (report.run_id, source.name, source.path, file_sha256(path)),
    )
    connection.commit()

    vault = PostgresVault(connection, vault_key)
    masks = MaskStore(connection)
    # Merchant names come from the reference data ingested before; they are not personal names.
    # 加盟店の名称は、先に取り込んだ参照データから取る。これは個人の氏名ではない。
    merchants = [row[0] for row in connection.execute("SELECT legal_name FROM merchants")]
    names = detector if source.name_model else None
    protector = Protector(tokenizer, vault, TextProtector(tokenizer, vault, names, merchants))
    events: Counter[str] = Counter()
    outbox: list[tuple[str, bytes, str]] = []
    try:
        for position, item in _items(source, path):
            report.read += 1
            try:
                model, protected = in_clear_zone(
                    source.name,
                    position,
                    lambda hidden, item=item: _protect(source, protector, item, hidden, connection, vault),
                )
                if source.sink == "stream":
                    outbox.append((model.customer_ref, model.model_dump_json().encode(), model.txn_id))
                    outcome = "inserted"
                else:
                    with connection.transaction():
                        outcome = store(connection, model)
            except IngestionError as error:
                report.rejected += 1
                _reject(connection, report.run_id, position, error.kind)
                continue
            except psycopg.Error as error:
                report.rejected += 1
                _reject(connection, report.run_id, position, type(error).__name__)
                continue
            setattr(report, _COUNTER[outcome], getattr(report, _COUNTER[outcome]) + 1)
            masks.add(protected.masks)
            events.update(event.kind for event in protected.events)
            if outcome == "inserted":
                _keep_events(connection, report.run_id, protected.events, _reference(model))
        vault.flush()
        masks.flush()
        if outbox:
            # First make the tokens known to the database, then let the events out.
            # 先にトークンをデータベースに覚えさせ、そのあとでイベントを外に出す。
            connection.commit()
            _publish(producer, outbox, source)
    except (UnprotectedFieldError, IngestionAborted) as error:
        connection.rollback()
        vault.discard()
        masks.discard()
        report.status = "failed"
        _finish(connection, report, events, failure=str(error))
        raise IngestionAborted(str(error)) from None
    _finish(connection, report, events, failure=None)
    return report


_COUNTER = {"inserted": "inserted", "updated": "updated", "duplicate": "duplicates"}


def _items(source: Source, path: Path):
    """The items of a source file. A file that cannot be read at all aborts the run, without details.

    ソースのファイルの項目。ファイルがまったく読めないときは、詳細なしで実行を止める。
    """
    kind = None
    try:
        yield from source.reader.items(path)
    except Exception as error:  # noqa: BLE001 - the message of a parser error may quote the file
        kind = type(error).__name__
    if kind:
        raise IngestionAborted(f"{kind} while reading {source.path}")


def _publish(producer: Producer, outbox: list[tuple[str, bytes, str]], source: Source) -> None:
    """Publish the protected events of one file and wait until the broker has them all.

    A failure stops the run without details; the file can simply be run again.

    ファイル1つぶんの保護したイベントを出し、ブローカーが全部を受け取るまで待つ。

    失敗したら、詳細なしで実行を止める。そのファイルは、もう一度流せばよい。
    """
    kind = None
    try:
        for key, value, txn_id in outbox:
            if not tracing.sampled(txn_id):
                producer.publish(TRANSACTIONS_TOPIC, key, value)
                continue
            # One transaction in a few is traced from here on; the trace travels in the headers.
            # 取引のうち一部を、ここから追う。トレースは、ヘッダーに載って運ばれる。
            with tracing.span("ingest.publish", txn__id=txn_id, ingest__source=source.name):
                producer.publish(TRANSACTIONS_TOPIC, key, value, tracing.headers())
        producer.flush()
    except Exception as error:  # noqa: BLE001 - a broker error must stop the run, whatever its type
        kind = type(error).__name__
    if kind:
        raise IngestionAborted(f"{kind} while publishing {source.name} to the event stream")


def _protect(
    source: Source,
    protector: Protector,
    item,
    hidden: list[str],
    connection: psycopg.Connection,
    vault: PostgresVault,
):
    """The work done inside the clear zone for one item: parse, hide from logs, protect, map.

    For a document that belongs to a dispute, the name of the dispute's account holder is added
    to the values to look for. The network file gave us that name when the dispute was ingested;
    it is read back from the vault here, inside the clear zone, by the process that holds the
    vault key anyway. A merchant's note that mentions the customer with no label and in a way the
    language model does not recognise is caught by this.

    Out: (the common model, the protected record with its masks and events).

    項目1つについて、平文の範囲の中で行う処理: 解析、ログから伏せる、保護、型への詰め替え。

    異議に属する文書では、その異議の口座の名義を「探す値」に足す。この名義は、異議を取り込んだときに
    ネットワークのファイルから得ている。ここでは、もともと保管庫の鍵を持っているプロセスが、
    平文の範囲の中で、保管庫から読み戻す。加盟店のメモが、ラベルなしで、しかも言語モデルが
    見分けられない書き方で顧客に触れていても、これで拾える。

    出力:（共通の型、マスクとイベントを持つ保護したレコード）。
    """
    record = source.reader.parse(item)
    if source.of_dispute:
        holder = connection.execute(
            "SELECT holder_name_token FROM disputes WHERE dispute_id = %s", (record["dispute_id"],)
        ).fetchone()
        if holder and holder[0]:
            record["names_in_pack"] = [*record["names_in_pack"], vault.reveal(holder[0])]
    hidden += sensitive_values(source.rules, record)
    protected = protector.protect(source.rules, record)
    return source.to_model(protected.fields), protected


def _reference(model: Model) -> str:
    """The identifier of a stored model, for a security event. An ID, never a value.

    保存した型の ID。セキュリティイベントに書く。ID であって、値ではない。
    """
    for name in ("doc_id", "dispute_id", "event_id", "txn_id", "merchant_id", "reason_code"):
        if hasattr(model, name):
            return str(getattr(model, name))
    return ""


def _reject(connection: psycopg.Connection, run_id: uuid.UUID, position: int, kind: str) -> None:
    """Note a rejected record: where it was and the kind of error.

    落ちたレコードを記録する: どこにあったかと、エラーの種類。
    """
    connection.execute(
        "INSERT INTO rejected_records (run_id, position, error_kind) VALUES (%s, %s, %s)",
        (run_id, position, kind),
    )


def _keep_events(connection: psycopg.Connection, run_id: uuid.UUID, events: list, reference: str) -> None:
    """Store the security events that are kept one by one.

    1件ずつ残すセキュリティイベントを保存する。
    """
    for event in events:
        if event.kind in KEPT_EVENTS:
            connection.execute(
                "INSERT INTO security_events (run_id, kind, source, field_name, detail, record_ref) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, event.kind, event.source, event.field_name, event.detail, reference),
            )


def _finish(connection: psycopg.Connection, report: RunReport, events: Counter, failure: str | None) -> None:
    """Write the counts and the final status of a run, and commit.

    実行の件数と最後の状態を書き、確定する。
    """
    connection.execute(
        "UPDATE ingestion_runs SET finished_at = now(), status = %s, failure = %s, records_read = %s, "
        "inserted = %s, updated = %s, duplicates = %s, rejected = %s, event_counts = %s WHERE run_id = %s",
        (
            report.status,
            failure,
            report.read,
            report.inserted if failure is None else 0,
            report.updated if failure is None else 0,
            report.duplicates if failure is None else 0,
            report.rejected if failure is None else 0,
            json.dumps(dict(events) if failure is None else {}),
            report.run_id,
        ),
    )
    connection.commit()
