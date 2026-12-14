"""The intake: reads the evidence that merchant users submitted, and makes documents of it.

    console --> API --> inbox folder + a row "received"          (the API opens nothing)
                             |
                         this process --> the same reading and protection as any ingested evidence
                             |                --> a document of the dispute, chunks, vectors
                             +--> the clear file is deleted; the row says "added" or "rejected"

Why a process of its own. A file from outside is the most hostile input this system takes: a PDF
or an image is parsed by large libraries, and its text holds a customer's personal data in clear.
Both belong where the rest of ingestion is: in a process that holds the keys for protection, is
not reachable from the network, and can fail on one file without taking the console down.

What it does with one upload:

    1. checks the file before reading its text: it is there, a PDF has at most 20 pages, an image
       is not larger than the image library accepts
    2. hands the uploads of one dispute to the ordinary ingestion as one pack, so that a name
       found after a label in one file is looked for in the others (see `EvidenceReader`)
    3. writes the outcome on the upload's row and in the audit log, and deletes the clear file,
       whatever the outcome
    4. cuts each new document into chunks at once and brings the vector index up to date; when
       the vector database is away, keyword search has the document and `make index` repairs later

    uv run python -m riskcopilot.ingestion.intake              # what is waiting now, then stop
    uv run python -m riskcopilot.ingestion.intake --watch 2    # look every 2 seconds

受け取り: 加盟店ユーザーが出した証拠を読み、文書にする。

なぜ、別のプロセスなのか。外から来たファイルは、この仕組みが受け取る入力の中で、いちばん危ない: PDF や画像は、
大きなライブラリが解析し、その文章には、顧客の個人データが平文で入っている。どちらも、ほかの取り込みと同じ
場所で扱う: 保護のための鍵を持ち、ネットワークから届かず、1つのファイルで失敗してもコンソールを巻き込まない
プロセス。

受付1件に対して行うこと:

    1. 文章を読む前に、ファイルを確かめる: ファイルがある、PDF は 20 ページまで、画像は、画像のライブラリが
       受け付ける大きさまで
    2. 1つの異議の受付を、1つのまとまりとして、ふつうの取り込みに渡す。あるファイルでラベルのあとに見つかった
       氏名を、ほかのファイルでも探すため（`EvidenceReader` を参照）
    3. 結果を、受付の行と監査ログに書き、平文のファイルを消す（結果がどうであっても）
    4. 新しい文書を、すぐにチャンクに切り、ベクトルの索引を最新にする。ベクトル DB が止まっていても、
       キーワード検索にはその文書があり、あとで `make index` が直す
"""

import argparse
import base64
import csv
import logging
import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path

import pdfplumber
import psycopg
from PIL import Image
from psycopg.rows import dict_row

from riskcopilot.access import audit
from riskcopilot.access.uploads import SUFFIX
from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.ingestion.mapping import to_evidence
from riskcopilot.ingestion.readers import EvidenceReader
from riskcopilot.ingestion.runner import IngestionAborted, Source, ingest_source
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.protection import Tokenizer
from riskcopilot.retrieval import indexer

logger = logging.getLogger("riskcopilot.intake")
ACTOR = "evidence-intake"
MAX_PAGES = 20
NOT_READ = "The file could not be read. Submit a clearer copy, or the document as a PDF."
NOT_FOUND = "The file was not received completely. Submit it again."
TOO_LONG = f"The PDF has more than {MAX_PAGES} pages. Submit the pages that matter for this dispute."
NOT_KEPT = "The file could not be stored safely, so it was not kept. Contact support if it happens again."
_COLUMNS = ("evidence_id", "dispute_id", "merchant_id", "uploaded_at", "file_name", "declared_type")


def unusable(path: Path, kind: str) -> str | None:
    """Why a file cannot be handed to the reader, or None when it can. Reads no text.

    Example: a PDF of 300 pages -> the sentence about too many pages; a JPEG that is not one -> NOT_READ.

    ファイルを読み取りに渡せない理由。渡せるなら None。文章は読まない。
    """
    if not path.is_file():
        return NOT_FOUND
    try:
        if kind == "pdf":
            with pdfplumber.open(path) as pdf:
                return TOO_LONG if len(pdf.pages) > MAX_PAGES else None
        with Image.open(path) as image:
            image.verify()
    except Exception:  # noqa: BLE001 - whatever a broken or hostile file raises, it is not read
        return NOT_READ
    return None


def _finish(connection: psycopg.Connection, upload: dict, status: str, detail: str = "") -> None:
    """Write what became of an upload, on its row and in the audit log.

    受付の結果を、行と監査ログに書く。
    """
    connection.execute(
        "UPDATE evidence_uploads SET status = %s, detail = %s, finished_at = now() WHERE upload_id = %s",
        (status, detail, upload["upload_id"]),
    )
    outcome = audit.DONE if status == "added" else audit.DENIED
    told = {"upload_id": str(upload["upload_id"]), "declared_type": upload["declared_type"], "why": detail}
    audit.append(
        connection,
        ACTOR,
        f"evidence_{status}",
        outcome,
        resource=f"dispute:{upload['dispute_id']}",
        detail=told,
    )


def take_in(
    connection: psycopg.Connection,
    inbox: Path,
    tokenizer: Tokenizer,
    vault_key: bytes,
    detector=None,
    index=None,
    embedder=None,
) -> Counter:
    """Read every upload that is waiting. Out: how many were added and how many rejected.

    In: an owner-role connection, the inbox folder, what ingestion needs for protection (the
    tokenizer, the vault key, optionally the name detector) and, optionally, the vector index and
    the embedder. The uploads of one dispute are read as one pack. Commits as it goes: a file is
    deleted only after its outcome is stored.

    待っている受付を、すべて読む。出力: 追加した数と、却下した数。
    入力: 持ち主の役割の接続、受け取り箱のフォルダ、取り込みが保護に使うもの（トークンを作る部品、保管庫の鍵、
    省略できる氏名の検出の部品）、省略できるベクトルの索引と embedding の部品。1つの異議の受付は、
    1つのまとまりとして読む。進むごとに確定する: ファイルを消すのは、結果を保存したあとだけ。
    """
    with connection.cursor(row_factory=dict_row) as cursor:
        waiting = cursor.execute(
            "SELECT upload_id, evidence_id, dispute_id, merchant_id, declared_type, format, received_at "
            "FROM evidence_uploads WHERE status = 'received' ORDER BY dispute_id, received_at"
        ).fetchall()
    connection.commit()
    done: Counter = Counter()
    packs: dict[str, list[dict]] = {}
    for upload in waiting:
        packs.setdefault(upload["dispute_id"], []).append(upload)
    for dispute_id, uploads in packs.items():
        with tempfile.TemporaryDirectory(prefix="intake-") as work:
            folder = Path(work) / "evidence"
            folder.mkdir()
            readable = []
            for upload in uploads:
                upload["source"] = inbox / f"{upload['upload_id']}{SUFFIX[upload['format']]}"
                upload["file_name"] = f"{upload['evidence_id']}{SUFFIX[upload['format']]}"
                problem = unusable(upload["source"], upload["format"])
                if problem:
                    _finish(connection, upload, "rejected", problem)
                    continue
                shutil.copyfile(upload["source"], folder / upload["file_name"])
                readable.append(upload)
            with open(folder / "uploads.csv", "w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, _COLUMNS)
                writer.writeheader()
                for upload in readable:
                    row = upload | {"uploaded_at": upload["received_at"].isoformat()}
                    writer.writerow({name: row[name] for name in _COLUMNS})
            connection.commit()
            aborted = False
            if readable:
                pack = Source(
                    "evidence_upload", "evidence", EvidenceReader(), "evidence", to_evidence, of_dispute=True
                )
                try:
                    ingest_source(connection, pack, Path(work), tokenizer, vault_key, detector)
                except IngestionAborted:
                    aborted = True
            for upload in readable:
                with connection.cursor(row_factory=dict_row) as cursor:
                    stored = cursor.execute(
                        "SELECT doc_id, kind, subject, body, dispute_id, merchant_id, declared_type, "
                        "extraction FROM documents WHERE doc_id = %s",
                        (f"evidence:{upload['evidence_id']}",),
                    ).fetchone()
                if aborted or stored is None:
                    _finish(connection, upload, "rejected", NOT_KEPT if aborted else NOT_READ)
                elif stored["extraction"] == "unreadable":
                    _finish(connection, upload, "rejected", NOT_READ)
                else:
                    indexer.index_document(connection, stored)
                    _finish(connection, upload, "added")
            connection.commit()
            for upload in uploads:
                upload["source"].unlink(missing_ok=True)
        done.update(
            connection.execute(
                "SELECT status FROM evidence_uploads WHERE upload_id = ANY(%s)",
                ([upload["upload_id"] for upload in uploads],),
            ).fetchall()
        )
        logger.info("dispute %s: %d uploads read", dispute_id, len(uploads))
    connection.commit()
    counts = Counter({status: count for (status,), count in done.items()})
    if counts["added"] and index is not None and embedder is not None:
        try:
            indexer.sync_vectors(connection, index, embedder)
            connection.commit()
        except Exception as error:  # noqa: BLE001 - keyword search has the document; `make index` repairs
            connection.rollback()
            logger.warning("vector index not updated (%s); run `make index` later", type(error).__name__)
    return counts


def main() -> int:
    """Command-line entry point: read what is waiting, once or every few seconds.

    コマンドラインの入口: 待っているものを読む。1回だけか、数秒ごとに。
    """
    parser = argparse.ArgumentParser(description="Read the evidence that merchant users submitted.")
    parser.add_argument("--watch", type=float, default=None, help="look again every this many seconds")
    parser.add_argument("--no-name-model", action="store_true", help="skip Presidio (rules only)")
    parser.add_argument("--no-vectors", action="store_true", help="leave the vector index to `make index`")
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("presidio-analyzer", "pdfminer", "PIL", "httpx"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    settings = get_settings()
    if settings.token_hmac_key is None or settings.vault_enc_key is None:
        raise RuntimeError("TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set (run `make setup`)")
    tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
    vault_key = base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value())
    detector = None
    if not args.no_name_model:
        from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector

        detector = PresidioDetector(DEFAULT_MODEL)
    index = embedder = None
    if not args.no_vectors:
        from riskcopilot.retrieval.__main__ import build

        index, embedder = build(settings)
    with psycopg.connect(owner_conninfo(settings)) as connection:
        while True:
            counts = take_in(
                connection, settings.upload_inbox_dir, tokenizer, vault_key, detector, index, embedder
            )
            if counts:
                logger.info("added %d  rejected %d", counts["added"], counts["rejected"])
            if args.watch is None:
                return 0
            time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
