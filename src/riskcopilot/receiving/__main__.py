"""Take in the files waiting in the inbox: inspect each, then hand what passed to ingestion.

    uv run python -m riskcopilot.receiving                     # the files in data/inbox, once
    uv run python -m riskcopilot.receiving --watch 2           # and again every 2 seconds
    uv run python -m riskcopilot.receiving --inbox some/folder

For every file one line says what happened, and a report is written next to the inbox
(`reports/`). A file ends in `done/`, `refused/` (the inspection refused it) or `held/` (not a
kind this command takes in). A file seen before, by its SHA-256, is not read again.

Ends with status 1 when a file was refused or a row was stopped; 0 otherwise. Suspected fraud
does not change the status: those rows are taken in, and scoring raises the alerts.

Transactions are published to the event stream; the worker scores and stores them.

受け取りフォルダーで待っているファイルを取り込む: 1つずつ確認し、通ったものを取り込みに渡す。

ファイルごとに、何が起きたかを1行で表示し、報告を受け取りフォルダーの横（`reports/`）に書く。
ファイルは `done/`、`refused/`（確認が断った）、`held/`（このコマンドが取り込まない種類）のどれかに移る。
SHA-256 で見て、前に見たファイルは、もう読まない。

ファイルを断ったか、行を止めたときは、状態 1 で終わる。それ以外は 0。不正の疑いは、状態を変えない:
その行は取り込み、alert を出すのは scoring の仕事。

取引は、イベントストリームに出す。ワーカーが scoring して保存する。
"""

import argparse
import base64
import hashlib
import json
import logging
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.ingestion.runner import SOURCES, IngestionAborted, RunReport, ingest_source
from riskcopilot.inspection import kinds
from riskcopilot.inspection.report import FileReport, inspect_bytes, records_of
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.tokens import Kind
from riskcopilot.receiving import shape
from riskcopilot.stream import TRANSACTIONS_DEAD_LETTERS, TRANSACTIONS_TOPIC

logger = logging.getLogger("riskcopilot.receiving")
BY_NAME = {source.name: source for source in SOURCES}
# The table and the column that hold the IDs of what a source brings.
# ソースが持ち込むものの ID を持つ、表と列。
KNOWN_IN = {
    shape.TRANSACTIONS: ("transactions", "txn_id"),
    shape.CHARGEBACKS_A: ("disputes", "dispute_id"),
    shape.CHARGEBACKS_B: ("disputes", "dispute_id"),
}
SEEN, REFUSED, HELD, TAKEN = "seen before", "refused", "held", "taken in"
# What ingestion is asked to do with a shaped file. Replaced in tests.
# 形をそろえたファイルを、取り込みに渡す関数。テストでは差し替える。
Admit = Callable[[shape.Shaped], RunReport]


@dataclass
class Received:
    """What happened to one file. / 1つのファイルに起きたこと。"""

    name: str
    sha256: str
    outcome: str
    why: str = ""
    inspection: dict = field(default_factory=dict)
    source: str | None = None
    handed_on: int = 0
    already_known: int = 0
    left_out: dict[str, int] = field(default_factory=dict)
    assumed: list[str] = field(default_factory=list)
    ingestion: dict[str, int] = field(default_factory=dict)

    @property
    def stopped_something(self) -> bool:
        """Whether a file was refused or a row was stopped. / ファイルを断ったか、行を止めたか。"""
        return self.outcome == REFUSED or bool(self.left_out) or bool(self.ingestion.get("rejected"))

    def line(self) -> str:
        """The file in one line, for the person who runs the command. / コマンドを動かす人のための、1行。"""
        if self.outcome != TAKEN:
            return f"{self.name}: {self.outcome}. {self.why}"
        suspected = self.inspection.get("rows_suspected_of_fraud", 0)
        left = sum(self.left_out.values())
        return (
            f"{self.name}: {self.outcome} as {self.source}. Rows read {self.inspection.get('rows', 0)}, "
            f"handed on {self.handed_on}, left out {left}, already known {self.already_known}, "
            f"suspected of fraud {suspected}."
        )


def known_ids(connection: psycopg.Connection, source: str, ids: list[str]) -> set[str]:
    """Which of these IDs the database already holds. / これらの ID のうち、データベースがすでに持つもの。"""
    table, column = KNOWN_IN[source]
    query = sql.SQL("SELECT {c} FROM {t} WHERE {c} = ANY(%s)").format(
        c=sql.Identifier(column), t=sql.Identifier(table)
    )
    return {row[0] for row in connection.execute(query, (ids,))}


def receive_bytes(
    name: str,
    raw: bytes,
    *,
    known: Callable[[str, list[str]], set[str]],
    holder_of: Callable[[str], str],
    admit: Admit,
    now: datetime | None = None,
) -> Received:
    """Inspect one file and hand what passed to ingestion. Out: what happened to it.

    In: the file, a function that says which IDs are already stored, one that turns a card number
    into a reference for its holder, and one that runs ingestion on a shaped file.
    A transaction that is already stored is not handed on again: sending a payment a second time
    is one of the things a bad file does. A chargeback that is already stored is handed on,
    because a network sends the same dispute again when its state changed.

    ファイル1つを確認し、通ったものを取り込みに渡す。出力: そのファイルに起きたこと。

    入力: ファイル、どの ID がすでに保存されているかを答える関数、カード番号を持ち主の参照に変える関数、
    形をそろえたファイルに取り込みを動かす関数。
    すでに保存されている取引は、もう渡さない: 同じ支払いをもう一度送るのは、悪いファイルがすることの1つ。
    すでに保存されている chargeback は、渡す。ネットワークは、状態が変わると、同じ異議をもう一度送るため。
    """
    result = Received(name, hashlib.sha256(raw).hexdigest(), TAKEN)
    report: FileReport = inspect_bytes(name, raw, now)
    result.inspection = report.as_dict()
    if report.verdict == "refused":
        result.outcome, result.why = REFUSED, "; ".join(report.reasons)
        return result
    text = kinds.decode(raw) or ""
    if report.kind not in kinds.RECORDS:
        shaped = _document(name, raw, text, report.kind, result.sha256, now)
        if shaped is None:
            result.outcome = HELD
            result.why = (
                f"Not taken in here (kind: {report.kind}); images are evidence, submitted on their dispute"
            )
            return result
        return _hand_on(result, shaped, admit)
    header, records = records_of(report.kind, text)
    what = shape.what_it_is(report, header, text)
    if what is None:
        result.outcome = HELD
        result.why = (
            "None of transactions (an ID, an amount and a time), a chargeback file of a known network, "
            "device and gateway logs or complaints"
        )
        return result
    if what == shape.DEVICE_LOGS:
        shaped = shape.json_records(what, report, text, "event_id")
    elif what == shape.COMPLAINTS:
        shaped = shape.json_records(what, report, text, "complaint_id")
    elif what == shape.TRANSACTIONS:
        shaped = shape.transactions(report, records, holder_of)
        again = known(what, shaped.ids)
        if again:
            shaped = shape.without(shaped, again)
            result.already_known = len(again)
    elif what == shape.CHARGEBACKS_A:
        shaped = shape.chargebacks_a(report, header, records)
    else:
        shaped = shape.chargebacks_b(report, text)
    return _hand_on(result, shaped, admit)


def _document(name: str, raw: bytes, text: str, kind: str, digest: str, now: datetime) -> shape.Shaped | None:
    """A document that passed, shaped for ingestion: an e-mail or a text as a complaint, a PDF as a
    policy. None for what is not taken in this way (an image).

    通った文書を、取り込みの形にする: メールや文章は苦情に、PDF はポリシーに。
    この方法で取り込まないもの（画像）は None。
    """
    if kind == "email":
        return shape.complaint_email(raw, digest)
    if kind == "text":
        return shape.complaint_text(text, digest, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if kind == "pdf":
        return shape.policy(name, raw, digest)
    return None


def _hand_on(result: Received, shaped: shape.Shaped, admit: Callable[[shape.Shaped], RunReport]) -> Received:
    """Hand a shaped file to ingestion and note what happened on the result. Out: the result.

    形をそろえたファイルを取り込みに渡し、起きたことを結果に書く。出力: 結果。
    """
    result.source, result.left_out = shaped.source, shaped.left_out
    result.assumed = [*result.assumed, *shaped.assumed]
    result.handed_on = len(shaped.ids)
    if shaped.ids:
        counts = admit(shaped)
        result.ingestion = {
            "read": counts.read, "inserted": counts.inserted, "updated": counts.updated,
            "duplicates": counts.duplicates, "rejected": counts.rejected,
        }  # fmt: skip
    return result


def receive_file(path: Path, **parts) -> list[Received]:
    """Receive a file, or every file inside a zip archive. Out: one result per file.

    ファイル1つ、または zip アーカイブの中の全ファイルを受け取る。出力: ファイルごとの結果。
    """
    if path.is_symlink() or path.stat().st_size > kinds.MAX_BYTES:
        why = "A link is not followed" if path.is_symlink() else kinds.REFUSED["too large"]
        return [Received(path.name, "", REFUSED, why)]
    raw = path.read_bytes()
    if kinds.kind_of(path.name, raw) != "archive":
        return [receive_bytes(path.name, raw, **parts)]
    members, reasons = kinds.archive_members(path)
    if reasons:
        return [Received(path.name, hashlib.sha256(raw).hexdigest(), REFUSED, "; ".join(reasons))]
    return [receive_bytes(f"{path.name}/{name}", content, **parts) for name, content in members]


def waiting(inbox: Path) -> list[Path]:
    """The files in the inbox itself, oldest first. Hidden files and the folders are left alone.

    受け取りフォルダー直下のファイル。古い順。隠しファイルとフォルダーには、触らない。
    """
    files = [item for item in inbox.iterdir() if item.is_file() and not item.name.startswith(".")]
    return sorted(files, key=lambda item: (item.stat().st_mtime, item.name))


def put_away(inbox: Path, path: Path, results: list[Received], seen: dict[str, str]) -> None:
    """Move a file out of the inbox, write its report and remember it.

    The folder says what happened: `refused`, `held`, or `done`. A name that is taken gets the
    start of the file's SHA-256 added.

    ファイルを受け取りフォルダーから移し、報告を書き、覚えておく。
    移す先のフォルダーが、起きたことを表す: `refused`、`held`、`done`。同じ名前がすでにあれば、
    ファイルの SHA-256 の先頭を足す。
    """
    digest = hashlib.sha256(path.read_bytes()).hexdigest() if not path.is_symlink() else ""
    outcomes = {result.outcome for result in results}
    folder = "refused" if REFUSED in outcomes else "held" if outcomes == {HELD} else "done"
    for name in (folder, "reports"):
        (inbox / name).mkdir(exist_ok=True)
    target = inbox / folder / path.name
    if target.exists():
        target = target.with_name(f"{path.stem}.{digest[:8]}{path.suffix}")
    report = {"file": path.name, "sha256": digest, "moved_to": folder, "files": [vars(r) for r in results]}
    (inbox / "reports" / f"{path.name}.{digest[:8]}.json").write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8"
    )
    path.rename(target)
    if digest:
        seen[digest] = path.name
        (inbox / ".received.json").write_text(json.dumps(seen, indent=2) + "\n", encoding="utf-8")


def take_in(inbox: Path, **parts) -> list[Received]:
    """Receive every file that waits in the inbox. Out: the results, in the order of the files.

    受け取りフォルダーで待っているファイルを、すべて受け取る。出力: ファイルの順に、結果。
    """
    ledger = inbox / ".received.json"
    seen: dict[str, str] = json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else {}
    everything = []
    for path in waiting(inbox):
        digest = "" if path.is_symlink() else hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            results = [Received(path.name, digest, SEEN, f"The same content arrived as {seen[digest]}")]
        else:
            results = receive_file(path, **parts)
        put_away(inbox, path, results, seen)
        for result in results:
            logger.info("%s", result.line())
        everything += results
    return everything


def main() -> int:
    """Read the options and take in the inbox, once or again and again. Returns the exit status.

    オプションを読み、受け取りフォルダーを取り込む。1回だけ、または繰り返し。終了コードを返す。
    """
    parser = argparse.ArgumentParser(description="Take in the files waiting in the inbox.")
    parser.add_argument("--inbox", type=Path, default=Path("data/inbox"))
    parser.add_argument("--watch", type=float, help="look again every this many seconds, until stopped")
    parser.add_argument("--no-name-model", action="store_true", help="skip Presidio (rules only)")
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("presidio-analyzer", "pdfminer", "PIL", "riskcopilot.ingestion"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    args.inbox.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    if settings.token_hmac_key is None or settings.vault_enc_key is None:
        raise RuntimeError("TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set (run `make setup`)")
    tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
    vault_key = base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value())
    detector = None
    if not args.no_name_model:
        from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector

        detector = PresidioDetector(DEFAULT_MODEL)
    from riskcopilot.stream.kafka import KafkaProducer, ensure_topics

    ensure_topics(settings.kafka_bootstrap, [TRANSACTIONS_TOPIC, TRANSACTIONS_DEAD_LETTERS])
    producer = KafkaProducer(settings.kafka_bootstrap)

    stopped = False
    with psycopg.connect(owner_conninfo(settings)) as connection:

        def admit(shaped: shape.Shaped) -> RunReport:
            """Run ingestion on a shaped file, from a folder nobody else can read, removed afterwards.

            形をそろえたファイルに、取り込みを動かす。ほかの誰も読めないフォルダーから読ませ、あとで消す。
            """
            with tempfile.TemporaryDirectory() as folder:
                write_files(Path(folder), shaped)
                source = BY_NAME[shaped.source]
                try:
                    return ingest_source(
                        connection, source, Path(folder), tokenizer, vault_key, detector, producer
                    )
                except IngestionAborted as error:
                    logger.error("%s stopped by ingestion: %s", shaped.source, error)
                    return RunReport(
                        shaped.source, uuid.UUID(int=0), rejected=len(shaped.ids), status="failed"
                    )

        parts = {
            "known": lambda source, ids: known_ids(connection, source, ids),
            "holder_of": lambda card: "CARD-" + tokenizer.token(Kind.PAN, card)[-16:],
            "admit": admit,
        }
        while True:
            results = take_in(args.inbox, **parts, now=datetime.now(UTC))
            stopped = stopped or any(result.stopped_something for result in results)
            if args.watch is None:
                break
            time.sleep(args.watch)
    return 1 if stopped else 0


def write_files(folder: Path, shaped: shape.Shaped) -> None:
    """Write the files of a shaped file under `folder`, making the folders they need.

    形をそろえたファイルのファイルを `folder` の下に書く。要るフォルダーも作る。
    """
    for relative, content in shaped.files().items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


if __name__ == "__main__":
    sys.exit(main())
