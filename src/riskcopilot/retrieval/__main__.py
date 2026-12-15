"""Command-line entry point for retrieval: build or repair the indexes, check them, and search.

    uv run python -m riskcopilot.retrieval index             # bring both indexes up to date
    uv run python -m riskcopilot.retrieval index --rebuild   # throw the vector index away and build it again
    uv run python -m riskcopilot.retrieval status            # are the two indexes in step?
    uv run python -m riskcopilot.retrieval search "may we store the CVV?" --kind policy
    uv run python -m riskcopilot.retrieval search "proof of delivery" --payment-method card --from 2026-11-20

`index` is also the repair after a vector database outage: it compares the vector index with the
chunks and writes only what is missing or out of date.

検索のコマンドラインの入口: 索引を作る・直す、確かめる、検索する。

`index` は、ベクトル DB の障害のあとの修復でもある: ベクトルの索引をチャンクと比べ、足りないものと
古いものだけを書く。
"""

import argparse
import json
import logging
from datetime import date

import psycopg

from riskcopilot.config import Settings, get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.retrieval.chunking import CASE_WORK, STAFF
from riskcopilot.retrieval.embedding import FastEmbedder
from riskcopilot.retrieval.indexer import status, sync_chunks, sync_vectors
from riskcopilot.retrieval.search import Retriever
from riskcopilot.retrieval.vectors import VectorIndex, connect

logger = logging.getLogger("riskcopilot.retrieval")


def build(settings: Settings) -> tuple[VectorIndex, FastEmbedder]:
    """The vector index and the embedder that the settings describe. Nothing is contacted yet.

    設定どおりの、ベクトルの索引と embedding の部品。まだどこにもつながない。
    """
    embedder = FastEmbedder(settings.embedding_cache_dir, settings.embedding_model)
    index = VectorIndex(
        connect(settings.qdrant_url), settings.qdrant_collection, embedder.name, embedder.size
    )
    return index, embedder


def main() -> None:
    """Read the options and run one command. Connects as the application role.

    オプションを読み、コマンドを1つ実行する。アプリ用の役割でつなぐ。
    """
    parser = argparse.ArgumentParser(description="Build, check and query the search indexes.")
    commands = parser.add_subparsers(dest="command", required=True)
    index_command = commands.add_parser("index", help="bring the chunks and the vector index up to date")
    index_command.add_argument("--rebuild", action="store_true", help="drop the vector index first")
    commands.add_parser("status", help="compare the chunks with the vector index")
    search_command = commands.add_parser("search", help="search the indexed chunks")
    search_command.add_argument("question")
    search_command.add_argument("--kind", action="append", choices=["policy", "complaint", "evidence"])
    search_command.add_argument("--dispute")
    search_command.add_argument("--merchant")
    search_command.add_argument("--reason-code")
    search_command.add_argument("--payment-method", choices=["card", "upi", "wallet", "netbanking"])
    search_command.add_argument("--from", dest="date_from", type=date.fromisoformat, metavar="YYYY-MM-DD")
    search_command.add_argument("--to", dest="date_to", type=date.fromisoformat, metavar="YYYY-MM-DD")
    search_command.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()

    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    index, embedder = build(settings)
    with psycopg.connect(app_conninfo(settings)) as connection:
        if args.command == "index":
            logger.info("chunks: %s", sync_chunks(connection))
            connection.commit()
            if args.rebuild and index.client.collection_exists(index.collection):
                index.drop()
            logger.info("vectors: %s", sync_vectors(connection, index, embedder))
            logger.info("status: %s", status(connection, index))
        elif args.command == "status":
            logger.info("%s", json.dumps(status(connection, index), indent=2))
        else:
            result = Retriever(index, embedder).search(
                connection,
                args.question,
                audiences=(STAFF, CASE_WORK),
                kinds=args.kind,
                dispute_id=args.dispute,
                merchant_id=args.merchant,
                reason_code=args.reason_code,
                payment_method=args.payment_method,
                date_from=args.date_from,
                date_to=args.date_to,
                limit=args.limit,
            )
            logger.info("mode: %s%s", result.mode, f" ({result.note})" if result.note else "")
            for hit in result.hits:
                logger.info(
                    "%.4f  kw %-4s vec %-4s %-28s %s | %s",
                    hit.score,
                    hit.keyword_rank or "-",
                    hit.vector_rank or "-",
                    hit.chunk_id,
                    hit.title[:40],
                    hit.section or hit.text[:60].replace("\n", " "),
                )


if __name__ == "__main__":
    main()
