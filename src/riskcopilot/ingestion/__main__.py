"""Command-line entry point of ingestion.

    uv run python -m riskcopilot.ingestion --data data/generated
    uv run python -m riskcopilot.ingestion --sources chargebacks_network_a device_gateway_logs
    uv run python -m riskcopilot.ingestion --no-name-model      # rules only, no Presidio

Transactions are published to the event stream; run the worker to store them:

    uv run python -m riskcopilot.worker --until-idle 5

It connects as the owner role, installs the log safety net, ingests the chosen sources in order
and prints one line of counts per source. It ends with a non-zero status if a file was stopped.

取り込みのコマンドラインの入口（使い方は上のとおり）。

持ち主の役割でつなぎ、ログの安全網を有効にし、選んだソースを順に取り込み、ソースごとに件数を1行
表示する。ファイルを止めたものがあれば、0 以外の終了コードで終わる。

取引はイベントストリームに出す。保存するには、ワーカーを動かす（上のコマンド）。
"""

import argparse
import base64
import logging
import sys
from pathlib import Path

import psycopg

from riskcopilot import tracing
from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.ingestion.runner import SOURCES, IngestionAborted, ingest_source
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.protection import Tokenizer
from riskcopilot.stream import TRANSACTIONS_DEAD_LETTERS, TRANSACTIONS_TOPIC

logger = logging.getLogger("riskcopilot.ingestion")


def main() -> int:
    """Read the options, ingest the sources and report. Returns the process exit status.

    オプションを読み、ソースを取り込み、結果を報告する。プロセスの終了コードを返す。
    """
    names = [source.name for source in SOURCES]
    parser = argparse.ArgumentParser(description="Ingest the raw sources into the database.")
    parser.add_argument("--data", type=Path, default=Path("data/generated"))
    parser.add_argument("--sources", nargs="*", choices=names, default=names)
    parser.add_argument("--no-name-model", action="store_true", help="skip Presidio (rules only)")
    args = parser.parse_args()

    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # Libraries used for reading must not log their input.
    # 読み取りに使うライブラリに、入力をログへ書かせない。
    for noisy in ("presidio-analyzer", "pdfminer", "PIL"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    settings = get_settings()
    if settings.token_hmac_key is None or settings.vault_enc_key is None:
        raise RuntimeError("TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set (run `make setup`)")
    tracing.configure(settings, "ingestion")
    tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
    vault_key = base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value())
    detector = None
    if not args.no_name_model:
        from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector

        detector = PresidioDetector(DEFAULT_MODEL)

    producer = None
    if any(source.sink == "stream" and source.name in args.sources for source in SOURCES):
        from riskcopilot.stream.kafka import KafkaProducer, ensure_topics

        ensure_topics(settings.kafka_bootstrap, [TRANSACTIONS_TOPIC, TRANSACTIONS_DEAD_LETTERS])
        producer = KafkaProducer(settings.kafka_bootstrap)

    failed = False
    with psycopg.connect(owner_conninfo(settings)) as connection:
        for source in SOURCES:
            if source.name not in args.sources:
                continue
            try:
                report = ingest_source(
                    connection, source, args.data, tokenizer, vault_key, detector, producer
                )
            except IngestionAborted as error:
                failed = True
                logger.error("%-24s stopped: %s", source.name, error)
                continue
            logger.info(
                "%-24s read %6d  inserted %6d  updated %4d  duplicates %6d  rejected %4d",
                report.source,
                report.read,
                report.inserted,
                report.updated,
                report.duplicates,
                report.rejected,
            )
    tracing.shutdown()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
