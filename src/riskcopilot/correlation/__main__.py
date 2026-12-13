"""Command-line entry point of correlation: detect the rings in the stored data and print them.

    uv run python -m riskcopilot.correlation

相関のコマンドラインの入口: 保存されているデータから不正グループを検出し、表示する。
"""

import logging

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.correlation.store import correlate
from riskcopilot.db.connection import app_conninfo
from riskcopilot.log_safety import install_log_redaction

logger = logging.getLogger("riskcopilot.correlation")


def main() -> None:
    """Connect as the application role, run ring detection, commit and print one line per ring.

    アプリ用の役割でつなぎ、不正グループの検出を実行し、確定して、グループごとに1行表示する。
    """
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with psycopg.connect(app_conninfo(get_settings())) as connection:
        result = correlate(connection)
        connection.commit()
        rows = connection.execute(
            "SELECT ring_id, customers, transactions, alerts, merchants, summary->'links' "
            "FROM rings WHERE merged_into IS NULL ORDER BY first_seen"
        ).fetchall()
    logger.info(
        "%d rings, %d customers, %d transactions",
        result["rings"],
        result["customers"],
        result["transactions"],
    )
    for ring_id, customers, transactions, alerts, merchants, links in rows:
        logger.info(
            "%s  customers %4d  transactions %4d  alerts %4d  merchants %3d  links %s",
            ring_id,
            customers,
            transactions,
            alerts,
            merchants,
            links,
        )


if __name__ == "__main__":
    main()
