"""Score every stored transaction again, from the beginning.

    uv run python -m riskcopilot.scoring.rescore
    uv run python -m riskcopilot.scoring.rescore --report docs/evidence/scoring-latency.json

Scores depend on the model file and on the rules. After either changes, this command deletes all
scores and alerts and computes them anew, passing the stored transactions through the scorer in
time order, exactly as the worker would have. It runs as the owner role, because the worker's
role may add scores but not delete them. It also measures how long scoring one transaction takes.

保存されているすべての取引を、最初から採点し直す。

スコアは、モデルのファイルとルールで決まる。どちらかを変えたあと、このコマンドは、スコアとアラートを
すべて消して計算し直す。保存されている取引を、ワーカーがやったのとまったく同じように、時刻の順に
採点の部品に通す。持ち主の役割で動かす。ワーカーの役割は、スコアを足せるが、消せないため。
取引1件の採点にかかる時間も測る。
"""

import argparse
import json
import logging
import time
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.correlation.store import correlate
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.scoring.features import FeatureState
from riskcopilot.scoring.history import load_declines, save_score, stored_transactions
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer

logger = logging.getLogger("riskcopilot.scoring")


def rescore(connection: psycopg.Connection, model: LinearModel) -> dict:
    """Replace all scores and alerts with those of `model`, in one database transaction.

    Out: {"transactions", "alerts", "high", "model_version", "latency_ms": {"p50", "p99", "max"}}.
    The latency is the time to compute one score (features, rules, model), without the database.

    すべてのスコアとアラートを、`model` によるものに置き換える。1つのデータベースのトランザクションで行う。

    出力: 上の辞書。latency は、スコア1つを計算する時間（特徴量、ルール、モデル）で、
    データベースの時間は含まない。
    """
    scorer = Scorer(model, FeatureState(load_declines(connection)))
    events = list(stored_transactions(connection))
    # Scores and alerts are replaced. Open cases stay, with their IDs, assignees and notes, and
    # only their alerts are counted anew.
    # スコアとアラートは置き換える。開いているケースは、ID・担当者・メモごと残し、アラートだけを数え直す。
    connection.execute("TRUNCATE alerts, scores")
    connection.execute("UPDATE cases SET alerts = 0, max_score = 0 WHERE status = 'open'")
    timings = []
    bands = {"none": 0, "review": 0, "high": 0}
    for event in events:
        started = time.perf_counter()
        score = scorer.score(event)
        scorer.observe(event)
        timings.append(time.perf_counter() - started)
        save_score(connection, event, score)
        bands[score.band] += 1
    # A case that no alert came back to is removed, unless a person has worked on it.
    # アラートが戻ってこなかったケースは消す。ただし、人が作業したケースは残す。
    connection.execute(
        "DELETE FROM cases c WHERE c.status = 'open' AND c.alerts = 0 AND c.assigned_to IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM case_notes n WHERE n.case_id = c.case_id) "
        "AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.case_id = c.case_id) "
        "AND NOT EXISTS (SELECT 1 FROM case_events e WHERE e.case_id = c.case_id)"
    )
    # The rings count alerts and point to cases, so they are brought up to date with them.
    # 不正グループはアラートを数え、ケースを指すので、それに合わせて最新にする。
    correlate(connection)
    connection.commit()
    timings.sort()

    def at(share: float) -> float:
        """The latency, in milliseconds, below which `share` of the scores were computed.

        スコアのうち `share` の割合が、この時間（ミリ秒）より短く計算された、という値。
        """
        return round(timings[min(len(timings) - 1, int(len(timings) * share))] * 1000, 4) if timings else 0.0

    return {
        "transactions": len(events),
        "alerts": bands["review"] + bands["high"],
        "high": bands["high"],
        "model_version": model.version,
        "latency_ms": {"p50": at(0.50), "p99": at(0.99), "max": at(1.0)},
    }


def main() -> None:
    """Command-line entry point: rescore with the packaged model file and report.

    コマンドラインの入口: パッケージに入っているモデルのファイルで採点し直し、結果を報告する。
    """
    parser = argparse.ArgumentParser(description="Score every stored transaction again.")
    parser.add_argument("--report", type=Path, help="write the counts and latency to this JSON file")
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        result = rescore(connection, LinearModel.load())
    logger.info("%s", json.dumps(result))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
