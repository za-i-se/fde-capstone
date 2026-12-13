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

Transactions are not handled here. They go through the event stream (step 3b).

取り込みを実行する: ソースのファイルごとに、読み、保護し、型に詰め、保存し、実行の記録を残す。

ファイル1つについての手順:

  1. `ingestion_runs` に1行書く（ファイル名、ハッシュ、状態 "running"）
  2. レコードを1件ずつ平文の範囲に通し（解析、保護、共通の型への詰め替え）、そのあと保存する。
     ここまでを、ファイルごとに1つのデータベースのトランザクションで行う
  3. 失敗したレコードは `rejected_records` に記録し（位置とエラーの種類だけ）、ファイルは先へ進む。
     保護の規則のない項目があれば、そのファイルを止め、そのファイルのものは何も残さない
  4. 実行の行に件数を書く: 読んだ数、入った数、更新した数、重複、落ちた数、イベント

同じファイルをもう一度流しても安全: どのレコードも ID で見つかり、重複として数えられる。

取引はここでは扱わない。取引はイベントストリームを通る（ステップ 3b）。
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

from riskcopilot.db.repository import store
from riskcopilot.db.vault_pg import MaskStore, PostgresVault
from riskcopilot.ingestion.clear_zone import IngestionError, in_clear_zone
from riskcopilot.ingestion.mapping import (
    to_complaint,
    to_dispute_a,
    to_dispute_b,
    to_log_event,
    to_merchant,
    to_reason_code,
)
from riskcopilot.ingestion.readers import CsvReader, EmlFolderReader, JsonLinesReader, XmlReader
from riskcopilot.models import Model
from riskcopilot.protection import Detector, Protector, TextProtector, Tokenizer, UnprotectedFieldError
from riskcopilot.protection.records import sensitive_values

logger = logging.getLogger(__name__)
# Events that are kept one by one. All others (a CVV removed from every card payment) are counted.
# 1件ずつ残すイベント。それ以外（カードの支払いのたびに取り除く CVV など）は、件数だけを残す。
KEPT_EVENTS = {"secret_removed", "card_number_in_text", "unknown_instrument_removed"}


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
) -> RunReport:
    """Ingest one source file and return its counts.

    In: an owner-role connection, the source, the data folder, the tokenizer, the vault key and an
    optional name detector. Out: a `RunReport`. Raises `IngestionAborted` when the file had to be
    stopped; its run row is then marked "failed" and none of its records is kept.

    ソースのファイル1つを取り込み、件数を返す。

    入力: 持ち主の役割の接続、ソース、データのフォルダ、トークンを作る部品、保管庫の鍵、
    氏名の検出の部品（省略できる）。出力: `RunReport`。ファイルを止めなければならなかったときは
    `IngestionAborted` を出す。そのとき実行の行は "failed" になり、そのファイルのレコードは1件も残らない。
    """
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
    protector = Protector(tokenizer, vault, TextProtector(tokenizer, vault, detector, merchants))
    events: Counter[str] = Counter()
    try:
        for position, item in _items(source, path):
            report.read += 1
            try:
                model, protected = in_clear_zone(
                    source.name, position, lambda hidden, item=item: _protect(source, protector, item, hidden)
                )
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


def _protect(source: Source, protector: Protector, item, hidden: list[str]):
    """The work done inside the clear zone for one item: parse, hide from logs, protect, map.

    Out: (the common model, the protected record with its masks and events).

    項目1つについて、平文の範囲の中で行う処理: 解析、ログから伏せる、保護、型への詰め替え。

    出力:（共通の型、マスクとイベントを持つ保護したレコード）。
    """
    record = source.reader.parse(item)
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
