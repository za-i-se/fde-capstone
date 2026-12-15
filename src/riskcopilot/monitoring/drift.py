"""Is the fraud model getting worse while it runs? A check on precision, recall and the spread of scores.

    uv run python -m riskcopilot.monitoring.drift
    uv run python -m riskcopilot.monitoring.drift --report-out docs/evidence/model-drift.json

The quality gate judges a model before it is released, on labelled data. After that the traffic
changes and the model does not. The health check of a release (releases.py) catches a sudden
change that a release causes; this check catches the slow one, from three signals:

- **Precision**, from what analysts decide: of the alerts raised in a week whose case is closed,
  the share closed as fraud. Degraded when the two newest weeks that can be judged are both under
  the gate's floor, or both far under the average of the weeks before them.
- **Recall**, from chargebacks: of the fraud a network confirmed (a lost dispute of the category
  fraud_unauthorised), the share that had raised an alert, over the four newest weeks that have
  any. Degraded under the gate's floor.
- **The spread of the scores**, which needs no outcome and so tells first: each week's scores over
  ten steps, compared with the first weeks by the population stability index. Above 0.25 the
  inputs have moved.

The weekly numbers and the two floors are views of the schema `metrics` (migration 0022), so the
console, the Grafana dashboard and this check read one definition. It reads and changes nothing,
and ends with 1 when the model is degraded, so that a scheduled run can open a task to retrain.

不正モデルは、動いているあいだに悪くなっていないか。precision、recall、スコアの散らばり方で調べる。

品質ゲートは、リリースの前に、ラベルつきのデータでモデルを判断する。そのあと、取引は変わるが、モデルは
変わらない。リリースの健康の検査（releases.py）は、リリースが起こす急な変化を捕まえる。この検査は、
ゆっくりした変化を、3つの合図から捕まえる:

- **Precision**。アナリストの判断から: ある週に出た alert のうち、ケースが閉じたものについて、fraud として
  閉じた割合。判断できる新しいほうから2つの週が、どちらもゲートの下限を下回るか、どちらも、その前の週の
  平均を大きく下回れば、悪化。
- **Recall**。チャージバックから: ネットワークが不正と認めたもの（区分が fraud_unauthorised で、負けた
  dispute）のうち、alert が出ていた割合。該当がある新しいほうから4つの週で数える。
  ゲートの下限を下回れば、悪化。
- **スコアの散らばり方**。結果を待たないので、いちばん先に分かる: 週ごとのスコアを 10 の区間に分け、最初の週と
  population stability index で比べる。0.25 を超えたら、入力が動いた。

週ごとの数字と2つの下限は、schema `metrics` の view（migration 0022）。コンソール、Grafana のダッシュボード、
この検査が、同じ定義を読む。読むだけで、何も変えない。モデルが悪化していれば 1 で終わる。定期的に動かして、
再学習の作業を起こせるようにするため。
"""

import argparse
import json
import math
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.release.gates import PRECISION_MIN, RECALL_MIN

# A week is judged on precision from this many judged alerts, and recall from this many confirmed frauds.
# 週の precision を判断するのに要る、判断済みの alert の数。recall を判断するのに要る、確定した不正の数。
JUDGED_MIN = 100
CONFIRMED_MIN = 100
# Precision this far under the average of the weeks before, two weeks in a row, is a degradation too.
# precision が、その前の週の平均をこれだけ下回る状態が2週続けば、それも悪化と見なす。
PRECISION_DROP = 0.15
# The spread of scores: how many of the first weeks are the reference, how many scores a week needs
# to be compared, and the index above which the spread has moved (the usual reading: under 0.1 no
# change, 0.1 to 0.25 some, above 0.25 a large one).
# スコアの散らばり方: 最初の何週を基準にするか。比べるのに要る、1週のスコアの数。散らばり方が動いたと
# 見なす指数（よく使われる読み方: 0.1 未満は変化なし、0.1〜0.25 はいくらか、0.25 超は大きい）。
REFERENCE_WEEKS = 2
SCORES_MIN = 1000
SHIFT_LIMIT = 0.25
STEPS = 10


def stability_index(expected: list[float], actual: list[float]) -> float:
    """The population stability index of two spreads over the same steps: 0 when they are the same.

    In: two lists of counts, step by step. A step that is empty on one side is counted as a very
    small share, so that the logarithm is defined. Example: ([50, 50], [50, 50]) -> 0.0;
    ([90, 10], [50, 50]) -> 0.879.

    同じ区間に分けた2つの散らばり方の、population stability index。同じなら 0。

    入力: 区間ごとの件数の並びを2つ。片方が空の区間は、ごく小さい割合として数える
    （対数を取れるようにするため）。
    """
    floor = 1e-4
    total_expected, total_actual = sum(expected) or 1, sum(actual) or 1
    index = 0.0
    for e, a in zip(expected, actual, strict=True):
        share_e, share_a = max(e / total_expected, floor), max(a / total_actual, floor)
        index += (share_a - share_e) * math.log(share_a / share_e)
    return round(index, 4)


def score_shift(connection: psycopg.Connection) -> list[dict]:
    """For each week with enough scores, how far its spread of scores is from the first weeks'.

    Out: [{"week", "scores", "index", "reference"}], oldest first. The first `REFERENCE_WEEKS`
    such weeks are the reference (their index is against their own sum, so it is small).

    スコアが十分にある週ごとに、スコアの散らばり方が、最初の週からどれだけ離れているか。

    出力: 上の辞書の並び（古い順）。条件を満たす最初の `REFERENCE_WEEKS` 週が基準（基準の週の指数は、
    基準の合計と比べるので、小さい）。
    """
    spread: dict = {}
    for week, step, scores in connection.execute(
        "SELECT week, step, scores FROM metrics.scores_by_week_and_step ORDER BY week, step"
    ):
        spread.setdefault(week, [0] * STEPS)[step - 1] += scores
    weeks = [week for week in sorted(spread) if sum(spread[week]) >= SCORES_MIN]
    reference = weeks[:REFERENCE_WEEKS]
    expected = [sum(spread[week][step] for week in reference) for step in range(STEPS)]
    return [
        {
            "week": week.date().isoformat(),
            "scores": sum(spread[week]),
            "index": stability_index(expected, spread[week]),
            "reference": week in reference,
        }
        for week in weeks
    ]


def weekly_quality(connection: psycopg.Connection) -> list[dict]:
    """Precision and recall week by week, as the view counts them, oldest first.

    Out: [{"week", "alerts", "judged_alerts", "precision", "confirmed_fraud", "recall"}];
    a share is None while nothing of that week is known.

    週ごとの precision と recall。view が数えたとおりに、古い順で返す。まだ何も分かっていない週の割合は None。
    """
    rows = connection.execute(
        "SELECT week, alerts, judged_alerts, alert_precision, confirmed_fraud, chargeback_recall "
        "FROM metrics.model_quality_by_week ORDER BY week"
    ).fetchall()
    return [
        {
            "week": week.date().isoformat(),
            "alerts": alerts,
            "judged_alerts": judged,
            "precision": None if precision is None else float(precision),
            "confirmed_fraud": confirmed,
            "recall": None if recall is None else float(recall),
        }
        for week, alerts, judged, precision, confirmed, recall in rows
    ]


def judge(weeks: list[dict], floor: tuple, shifts: list[dict]) -> dict:
    """Judge the model from the weekly numbers, the two floors and the spread of scores.

    In: `weekly_quality`, the one row of the view `metrics.model_quality_floor`, and `score_shift`.
    Out: {"degraded": bool, "reasons": [sentences, empty when healthy], "precision": {...},
    "recall": {...}, "score_shift": {...}, "weeks", "limits": {...}}.
    Each signal says whether it could be judged at all: with too little known it is not degraded.

    週ごとの数字、2つの下限、スコアの散らばり方から、モデルを判断する。

    入力: `weekly_quality`、view `metrics.model_quality_floor` の1行、`score_shift`。
    出力: 上の辞書。それぞれの合図は、そもそも判断できたかどうかも返す: 分かっていることが少なすぎるときは、
    悪化とはしない。
    """
    judged_weeks, lowest, highest, precision_below, confirmed, recall, recall_below = floor
    reasons = []

    judged = [week for week in weeks if week["judged_alerts"] >= JUDGED_MIN]
    newest, before = judged[-2:], judged[:-2]
    usual = round(sum(week["precision"] for week in before) / len(before), 4) if before else None
    dropped = (
        usual is not None
        and len(newest) == 2
        and all(week["precision"] <= usual - PRECISION_DROP for week in newest)
    )
    if precision_below:
        reasons.append(
            f"precision is under the floor of {PRECISION_MIN:.0%} two weeks in a row "
            f"({float(lowest):.1%} and {float(highest):.1%})"
        )
    elif dropped:
        said = " and ".join(f"{week['precision']:.1%}" for week in newest)
        reasons.append(
            f"precision fell to {said}, {PRECISION_DROP * 100:.0f} points or more under the {usual:.1%} "
            "of the weeks before"
        )
    if recall_below:
        reasons.append(
            f"recall on fraud confirmed by chargeback is {float(recall):.1%}, under the floor of "
            f"{RECALL_MIN:.0%} ({confirmed} confirmed)"
        )
    compared = [week for week in shifts if not week["reference"]]
    moved = [week for week in compared if week["index"] > SHIFT_LIMIT]
    if moved:
        reasons.append(
            f"the scores of the week of {moved[-1]['week']} are spread differently from the first weeks "
            f"(stability index {moved[-1]['index']}, limit {SHIFT_LIMIT})"
        )
    return {
        "degraded": bool(reasons),
        "reasons": reasons,
        "precision": {
            "judged": judged_weeks == 2,
            "newest_weeks": [week["precision"] for week in newest],
            "usual_before": usual,
            "below_floor": bool(precision_below),
            "dropped": bool(dropped) and not precision_below,
        },
        "recall": {
            "judged": confirmed >= CONFIRMED_MIN,
            "confirmed_fraud": int(confirmed),
            "value": None if recall is None else float(recall),
            "below_floor": bool(recall_below),
        },
        "score_shift": {
            "judged": bool(compared),
            "highest_index": max((week["index"] for week in compared), default=None),
            "moved": bool(moved),
            "weeks": shifts,
        },
        "weeks": weeks,
        "limits": {
            "precision_floor": PRECISION_MIN,
            "precision_drop": PRECISION_DROP,
            "recall_floor": RECALL_MIN,
            "judged_alerts_a_week": JUDGED_MIN,
            "confirmed_fraud": CONFIRMED_MIN,
            "score_shift": SHIFT_LIMIT,
        },
    }


def check(connection: psycopg.Connection) -> dict:
    """Read what is known now and judge the model on it (see `judge` for what comes back).

    いま分かっていることを読み、それでモデルを判断する（返すものは `judge` を参照）。
    """
    floor = connection.execute(
        "SELECT precision_weeks_judged, precision_lowest, precision_highest, precision_below_floor, "
        "recall_confirmed_fraud, recall, recall_below_floor FROM metrics.model_quality_floor"
    ).fetchone()
    return judge(weekly_quality(connection), floor, score_shift(connection))


def main() -> int:
    """Print the check; exit with 1 when the model is degraded.

    検査の結果を表示する。モデルが悪化していれば 1 で終わる。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--report-out", type=Path, help="also write the result to this JSON file")
    arguments = parser.parse_args()
    with psycopg.connect(app_conninfo(get_settings())) as connection:
        found = check(connection)
    text = json.dumps(found, indent=2) + "\n"
    sys.stdout.write(text)
    if arguments.report_out:
        arguments.report_out.write_text(text, encoding="utf-8")
    return 1 if found["degraded"] else 0


if __name__ == "__main__":
    sys.exit(main())
