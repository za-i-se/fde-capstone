"""Score every stored transaction again, from the beginning.

    uv run python -m riskcopilot.scoring.rescore
    uv run python -m riskcopilot.scoring.rescore --report docs/evidence/scoring-latency.json
    uv run python -m riskcopilot.scoring.rescore --scored-by lr-20261126-40f5eb37 rules-3f9a1c2b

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
from riskcopilot.scoring.history import load_declines, running_rules, save_score, stored_transactions
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer

logger = logging.getLogger("riskcopilot.scoring")

# Transactions whose alert a person has judged: the alert is in a closed case. Scoring again leaves
# their score and their alert as they are, because the outcome of the case was given for exactly those.
# 人が判断したアラートの取引: そのアラートは、閉じたケースに入っている。採点をやり直しても、その
# スコアとアラートはそのままにする。ケースの outcome は、まさにそれに対して付けられたものだから。
_JUDGED = "SELECT a.txn_id FROM alerts a JOIN cases c USING (case_id) WHERE c.status = 'closed'"


def rescore(connection: psycopg.Connection, model: LinearModel) -> dict:
    """Replace all scores and alerts with those of `model`, in one database transaction.

    What a person judged is kept: a transaction whose alert is in a closed case keeps its score
    and its alert, and only adds to the history the later scores are computed from.

    Out: {"transactions", "alerts", "high", "judged_kept", "model_version",
    "latency_ms": {"p50", "p99", "max"}}. `transactions`, `alerts` and `high` count what was
    computed anew. The latency is the time to compute one score (features, rules, model),
    without the database.

    すべてのスコアとアラートを、`model` によるものに置き換える。1つのデータベースのトランザクションで行う。

    人が判断したものは残す: アラートが閉じたケースに入っている取引は、スコアもアラートもそのままにし、
    あとの取引のスコアを計算するための履歴にだけ加える。

    出力: 上の辞書。`transactions`・`alerts`・`high` は、計算し直したものの件数。latency は、
    スコア1つを計算する時間（特徴量、ルール、モデル）で、データベースの時間は含まない。
    """
    scorer = Scorer(model, FeatureState(load_declines(connection)))
    events = list(stored_transactions(connection))
    # Scores and alerts are replaced. Open cases stay, with their IDs, assignees and notes, and
    # only their alerts are counted anew.
    # スコアとアラートは置き換える。開いているケースは、ID・担当者・メモごと残し、アラートだけを数え直す。
    judged = {row[0] for row in connection.execute(_JUDGED)}
    if judged:
        connection.execute(
            "DELETE FROM scores s WHERE NOT EXISTS (SELECT 1 FROM alerts a JOIN cases c USING (case_id) "
            "WHERE a.txn_id = s.txn_id AND c.status = 'closed')"
        )
        connection.execute(
            "DELETE FROM alerts a WHERE NOT EXISTS (SELECT 1 FROM cases c WHERE c.case_id = a.case_id "
            "AND c.status = 'closed')"
        )
    else:
        connection.execute("TRUNCATE alerts, scores")
    connection.execute("UPDATE cases SET alerts = 0, max_score = 0 WHERE status = 'open'")
    timings = []
    bands = {"none": 0, "review": 0, "high": 0}
    for event in events:
        if event.txn_id in judged:
            scorer.observe(event)
            continue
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
        "transactions": len(events) - len(judged),
        "alerts": bands["review"] + bands["high"],
        "high": bands["high"],
        "judged_kept": len(judged),
        "model_version": model.version,
        "latency_ms": {"p50": at(0.50), "p99": at(0.99), "max": at(1.0)},
    }


def rescore_release(
    connection: psycopg.Connection, model: LinearModel, model_version: str, rules: str
) -> dict:
    """Compute again only what one release scored, with `model` and the rules of this process.

    For after a bad release was rolled back. The scores of that release are found by the model
    and rules they name. Their alerts go with them. Then every stored transaction passes the
    scorer in time order, as in `rescore`, but only the ones that lost their score get a new one:
    the others only add to the history, which they did before as well, so their scores stand.

    Cases follow their alerts. A case that got or lost an alert has its count, highest score and
    times worked out again from the alerts it holds now. A case left without any alert is
    removed unless a person has worked on it, the same rule as in `rescore`.

    What a person judged is kept, as in `rescore`: a score of that release whose alert is in a
    closed case stays, with its alert. A false alarm that the bad release raised and that an
    analyst closed remains on record as that release's false alarm.

    Out: {"transactions", "alerts_removed", "alerts_now", "cases_touched", "cases_removed",
    "judged_kept", "model_version", "rules_version"}; the last two are those of the new scores.

    あるリリースが採点したものだけを、`model` と、このプロセスのルールで計算し直す。

    悪いリリースを戻したあとに使う。そのリリースのスコアは、スコアに入っているモデルとルールの名前で探す。
    そのアラートも一緒に消す。そのあと、保存されているすべての取引を、`rescore` と同じく時刻の順に採点の部品に
    通す。ただし、新しいスコアを付けるのは、スコアを失った取引だけ: ほかの取引は履歴に加わるだけで、
    これは前と同じ。だから、ほかの取引のスコアは変わらない。

    ケースは、アラートに従う。アラートが増えたか減ったケースは、件数・最高スコア・時刻を、いま持っている
    アラートから求め直す。アラートが1件もなくなったケースは消す。ただし、人が作業したケースは残す
    （`rescore` と同じ決まり）。

    人が判断したものは、`rescore` と同じく残す: そのリリースのスコアでも、アラートが閉じたケースに入って
    いるものは、アラートごと残る。悪いリリースが出し、アナリストが閉じた false alarm は、そのリリースの
    false alarm として記録に残る。

    出力: 上の辞書。最後の2つは、新しいスコアのもの。
    """
    affected = {
        row[0]
        for row in connection.execute(
            "SELECT txn_id FROM scores WHERE model_version = %s AND rules_version IS NOT DISTINCT FROM %s",
            (model_version, rules),
        )
    }
    judged = affected & {row[0] for row in connection.execute(_JUDGED)}
    affected -= judged
    ids = list(affected)
    touched = {
        row[0]
        for row in connection.execute("SELECT DISTINCT case_id FROM alerts WHERE txn_id = ANY(%s)", (ids,))
    }
    removed = connection.execute("DELETE FROM alerts WHERE txn_id = ANY(%s)", (ids,)).rowcount
    connection.execute("DELETE FROM scores WHERE txn_id = ANY(%s)", (ids,))
    scorer = Scorer(model, FeatureState(load_declines(connection)))
    alerts_now = 0
    for event in stored_transactions(connection):
        if event.txn_id in affected:
            case_id = save_score(connection, event, scorer.score(event))
            if case_id is not None:
                touched.add(case_id)
                alerts_now += 1
        scorer.observe(event)
    cases = list(touched)
    connection.execute(
        "UPDATE cases c SET alerts = coalesce(held.alerts, 0), max_score = coalesce(held.max_score, 0), "
        "opened_at = coalesce(held.first_at, c.opened_at), "
        "last_alert_at = coalesce(held.last_at, c.last_alert_at) "
        "FROM (SELECT wanted.case_id, a.alerts, a.max_score, a.first_at, a.last_at "
        "      FROM unnest(%s::bigint[]) AS wanted(case_id) "
        "      LEFT JOIN (SELECT case_id, count(*) AS alerts, max(score) AS max_score, "
        "                        min(raised_at) AS first_at, max(raised_at) AS last_at "
        "                 FROM alerts GROUP BY case_id) a USING (case_id)) held "
        "WHERE c.case_id = held.case_id AND c.status = 'open'",
        (cases,),
    )
    cases_removed = connection.execute(
        "DELETE FROM cases c WHERE c.case_id = ANY(%s) AND c.status = 'open' AND c.alerts = 0 "
        "AND c.assigned_to IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM case_notes n WHERE n.case_id = c.case_id) "
        "AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.case_id = c.case_id) "
        "AND NOT EXISTS (SELECT 1 FROM case_events e WHERE e.case_id = c.case_id)",
        (cases,),
    ).rowcount
    correlate(connection)
    connection.commit()
    return {
        "transactions": len(affected),
        "alerts_removed": removed,
        "alerts_now": alerts_now,
        "cases_touched": len(cases),
        "cases_removed": cases_removed,
        "judged_kept": len(judged),
        "model_version": model.version,
        "rules_version": running_rules(),
    }


def main() -> None:
    """Command-line entry point: rescore with the packaged model file and report.

    コマンドラインの入口: パッケージに入っているモデルのファイルで採点し直し、結果を報告する。
    """
    parser = argparse.ArgumentParser(description="Score every stored transaction again.")
    parser.add_argument("--report", type=Path, help="write the counts and latency to this JSON file")
    parser.add_argument(
        "--scored-by",
        nargs=2,
        metavar=("MODEL_VERSION", "RULES_VERSION"),
        help="compute again only what the release with this model and these rules scored",
    )
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        if args.scored_by:
            result = rescore_release(connection, LinearModel.load(), *args.scored_by)
        else:
            result = rescore(connection, LinearModel.load())
    logger.info("%s", json.dumps(result))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
