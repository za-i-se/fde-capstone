"""Is the release that scores now behaving like the one before it? A check on the share of alerts.

    uv run python -m riskcopilot.monitoring.releases

A release can pass every gate and still be wrong on traffic the gates never saw. What shows it
first in operation is the share of transactions that raise an alert: a rule or a model that went
wrong moves it at once. Every score says which model and which rules made it, so the share can
be read per release, and the newest can be compared with the one before.

The check is unhealthy when the newest release has scored enough transactions to judge and
raises alerts at `FACTOR` times the share of the release before it, or more. The brief's example
of a bad release is one that "doubles false positives"; hence 2.

It reads the scores table as the application role and changes nothing. Decision record: ADR 0029.

いま採点しているリリースは、その前のリリースと同じように振る舞っているか。アラートの割合で調べる。

リリースは、すべてのゲートを通っても、ゲートが見たことのない取引に対しては誤っていることがある。
運用で最初にそれが現れるのは、取引のうちアラートになる割合: ルールやモデルが誤ると、すぐに動く。
スコアには、どのモデルとどのルールで採点したかが入っているので、この割合をリリースごとに読める。
だから、いちばん新しいリリースを、その前のリリースと比べられる。

いちばん新しいリリースが、判断できるだけの件数を採点していて、アラートの割合が前のリリースの
`FACTOR` 倍以上なら、異常とする。課題文の悪いリリースの例が「誤検知を倍にする」なので、2 にした。

アプリ用の役割でスコアの表を読むだけで、何も変えない。決定の記録: ADR 0029。
"""

import argparse
import json
import sys

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo

# How many of a release's newest scores are looked at, how many the newest release must have
# before it is judged, and how much higher its share of alerts may be.
# リリースごとに、新しいほうから何件のスコアを見るか。いちばん新しいリリースを判断するのに必要な件数。
# アラートの割合が、何倍まで高くてよいか。
WINDOW = 2000
MINIMUM = 200
FACTOR = 2.0
# The share of the release before is never taken as lower than this, so that a release whose
# traffic happened to raise no alert does not make every successor look bad.
# 前のリリースの割合は、これより低いとは見なさない。たまたまアラートが0件だったリリースのせいで、
# 次のリリースがすべて異常に見えることを防ぐ。
FLOOR = 0.02


def alert_shares(connection: psycopg.Connection, window: int = WINDOW) -> list[dict]:
    """For each release that has scores, the share of its newest `window` scores that raised an alert.

    Out: one dict for each (model version, rules version), the one that scored last first:
    {"model_version", "rules_version", "scored", "alerts", "high", "share", "first_at", "last_at"}.
    Scores from before the rules were recorded have "unrecorded" as their rules version.

    スコアのあるリリースごとに、新しいほうから `window` 件のスコアのうち、アラートになった割合。

    出力:（モデルの版、ルールの版）ごとに辞書1つ。最後に採点したものが先頭。
    ルールを記録する前のスコアは、ルールの版が "unrecorded" になる。
    """
    rows = connection.execute(
        "WITH numbered AS ("
        "  SELECT model_version, coalesce(rules_version, 'unrecorded') AS rules_version, band, scored_at, "
        "         row_number() OVER (PARTITION BY model_version, coalesce(rules_version, 'unrecorded') "
        "                            ORDER BY scored_at DESC, txn_id) AS place "
        "  FROM scores) "
        "SELECT model_version, rules_version, count(*), count(*) FILTER (WHERE band <> 'none'), "
        "       count(*) FILTER (WHERE band = 'high'), min(scored_at), max(scored_at) "
        "FROM numbered WHERE place <= %s GROUP BY model_version, rules_version ORDER BY max(scored_at) DESC",
        (window,),
    ).fetchall()
    return [
        {
            "model_version": model,
            "rules_version": rules,
            "scored": scored,
            "alerts": alerts,
            "high": high,
            "share": round(alerts / scored, 4),
            "first_at": first.isoformat(),
            "last_at": last.isoformat(),
        }
        for model, rules, scored, alerts, high, first, last in rows
    ]


def health(
    connection: psycopg.Connection, window: int = WINDOW, minimum: int = MINIMUM, factor: float = FACTOR
) -> dict:
    """Compare the release that scored last with the one before it.

    Out: {"healthy": bool, "reason": one sentence, "now": its shares, "before": the other's or None}.

    最後に採点したリリースを、その前のリリースと比べる。

    出力: {"healthy": 真偽, "reason": 理由の1文, "now": その割合, "before": 前のリリースの割合か None}。
    """
    shares = alert_shares(connection, window)
    if not shares:
        return {"healthy": True, "reason": "nothing has been scored yet", "now": None, "before": None}
    now, before = shares[0], shares[1] if len(shares) > 1 else None
    if before is None:
        return {"healthy": True, "reason": "only one release has scored", "now": now, "before": None}
    if now["scored"] < minimum:
        reason = f"the newest release has scored {now['scored']} transactions; it is judged from {minimum}"
        return {"healthy": True, "reason": reason, "now": now, "before": before}
    limit = factor * max(before["share"], FLOOR)
    if now["share"] >= limit:
        reason = (
            f"the newest release raises alerts on {now['share']:.1%} of its transactions, "
            f"the release before on {before['share']:.1%}: {factor:g} times or more"
        )
        return {"healthy": False, "reason": reason, "now": now, "before": before}
    reason = (
        f"{now['share']:.1%} of transactions raise an alert, {before['share']:.1%} with the release before"
    )
    return {"healthy": True, "reason": reason, "now": now, "before": before}


def main() -> int:
    """Print the health of the release that scores now; exit with 1 when it is unhealthy.

    いま採点しているリリースの健康を表示する。異常なら 1 で終わる。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--window", type=int, default=WINDOW)
    arguments = parser.parse_args()
    with psycopg.connect(app_conninfo(get_settings())) as connection:
        found = health(connection, arguments.window)
    sys.stdout.write(json.dumps(found, indent=2) + "\n")
    return 0 if found["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())
