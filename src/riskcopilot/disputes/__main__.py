"""Command-line entry point for disputes: the work queue and the evidence pack of one dispute.

    uv run python -m riskcopilot.disputes queue            # at risk: overdue or due within 48 hours
    uv run python -m riskcopilot.disputes queue --all      # the whole queue
    uv run python -m riskcopilot.disputes evidence CB-77812
    uv run python -m riskcopilot.disputes draft CB-77812        # with the configured model
    uv run python -m riskcopilot.disputes draft CB-77812 --fake # with the stand-in model

異議のコマンドラインの入口: 作業キューと、異議1件の証拠の一式。
"""

import argparse
import json
import logging
from collections import Counter

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import at_risk, now_for, work_queue
from riskcopilot.disputes.drafting import draft_representment
from riskcopilot.disputes.evidence import assemble
from riskcopilot.llm.gateway import build_gateway
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.retrieval.__main__ import build
from riskcopilot.retrieval.search import Retriever

logger = logging.getLogger("riskcopilot.disputes")


def main() -> None:
    """Read the options and print the queue or one evidence pack. Connects as the application role.

    オプションを読み、キューか、証拠の一式1件を表示する。アプリ用の役割でつなぐ。
    """
    parser = argparse.ArgumentParser(description="Dispute deadlines and evidence.")
    commands = parser.add_subparsers(dest="command", required=True)
    queue = commands.add_parser("queue", help="open disputes, most urgent first")
    queue.add_argument("--all", action="store_true", help="also list disputes that are not at risk")
    queue.add_argument("--limit", type=int, default=25)
    evidence = commands.add_parser("evidence", help="the evidence pack of one dispute")
    evidence.add_argument("dispute_id")
    draft = commands.add_parser("draft", help="draft the representment of one dispute, with cited sources")
    draft.add_argument("dispute_id")
    draft.add_argument("--fake", action="store_true", help="use the stand-in model (no network, no cost)")
    args = parser.parse_args()

    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    settings = get_settings()
    now = now_for(settings)
    with psycopg.connect(app_conninfo(settings)) as connection:
        if args.command == "queue":
            everything = work_queue(connection, now)
            items = everything if args.all else at_risk(connection, now)
            logger.info("as of %s: %s", now.isoformat(), dict(Counter(item.bucket for item in everything)))
            for item in items[: args.limit]:
                logger.info(
                    "%-9s %-9s due %s (%7.1f h)  %-22s %12s %s  %s",
                    item.bucket,
                    item.dispute_id,
                    item.due_at.strftime("%Y-%m-%d %H:%M"),
                    item.hours_left,
                    item.category,
                    f"{item.amount:,.2f}",
                    item.currency,
                    "evidence complete"
                    if item.evidence_complete
                    else "missing: " + ", ".join(item.missing_evidence),
                )
            return
        if args.command == "draft":
            index, embedder = build(settings)
            gateway = build_gateway(settings, fake=args.fake)
            result = draft_representment(connection, args.dispute_id, gateway, Retriever(index, embedder))
            connection.commit()
            logger.info("status: %s%s", result.status, f" (model: {result.model})" if result.model else "")
            for line in [result.message, *result.notes, "", result.letter]:
                logger.info("%s", line)
            for claim in result.dropped:
                logger.info("dropped: %s -> %s %s", claim.text, claim.reason, list(claim.unsupported))
            return
        pack = assemble(connection, args.dispute_id)
    summary = {
        "dispute_id": pack.dispute_id,
        "found": pack.found,
        "category": pack.category,
        "status": pack.status,
        "amount": str(pack.amount),
        "due_at": pack.due_at.isoformat() if pack.due_at else None,
        "merchant": pack.merchant_name,
        "required": pack.required,
        "on_file": pack.on_file,
        "missing": pack.missing,
        "sufficient": pack.sufficient,
        "documents": [(d.doc_id, d.declared_type, d.extraction) for d in pack.documents],
        "transaction_score": pack.transaction and pack.transaction.get("score"),
        "customer_history": {k: str(v) for k, v in pack.customer_history.items()},
        "complaints": pack.complaints,
        "case_id": pack.case_id,
        "ring_id": pack.ring_id,
        "customer_case": pack.customer_case and pack.customer_case["verdict"],
        "notes": pack.notes,
    }
    logger.info("%s", json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
