"""Model drift: precision from outcomes, recall from confirmed chargebacks, the spread of scores.

モデルのドリフト: outcome からの precision、確定したチャージバックからの recall、スコアの散らばり方。
"""

import re
from datetime import UTC, datetime

from riskcopilot.db.migrate import MIGRATIONS
from riskcopilot.monitoring import drift
from riskcopilot.release.gates import PRECISION_MIN, RECALL_MIN

NOW = datetime(2026, 12, 2, tzinfo=UTC)
HEALTHY_FLOOR = (2, 0.90, 0.95, False, 300, 0.85, False)


def week(
    day: str, judged: int, precision: float | None, confirmed: int = 0, recall: float | None = None
) -> dict:
    """One week as `weekly_quality` returns it. / `weekly_quality` が返す形の、週1つ。"""
    return {
        "week": day,
        "alerts": judged + 50,
        "judged_alerts": judged,
        "precision": precision,
        "confirmed_fraud": confirmed,
        "recall": recall,
    }


def shift(day: str, index: float, reference: bool = False) -> dict:
    """One week as `score_shift` returns it. / `score_shift` が返す形の、週1つ。"""
    return {"week": day, "scores": 5000, "index": index, "reference": reference}


def test_stability_index_is_zero_for_the_same_spread_and_grows_as_the_spreads_part():
    """The same spread: 0. A little different: under 0.1. Very different, or a step emptied: above 0.25.

    同じ散らばり方: 0。少し違う: 0.1 未満。大きく違う、または区間が空になった: 0.25 超。
    """
    same = drift.stability_index([400, 300, 200, 100], [40, 30, 20, 10])
    close = drift.stability_index([400, 300, 200, 100], [380, 310, 205, 105])
    apart = drift.stability_index([400, 300, 200, 100], [100, 200, 300, 400])
    emptied = drift.stability_index([400, 300, 200, 100], [500, 500, 0, 0])

    assert same == 0.0 and 0 < close < 0.1 < drift.SHIFT_LIMIT < apart
    assert emptied > drift.SHIFT_LIMIT
    assert drift.stability_index([90, 10], [50, 50]) == 0.8789


def test_model_that_holds_is_not_degraded_and_says_what_it_was_judged_on():
    """Precision steady, recall above the floor, scores spread as before: healthy, with the numbers shown.

    precision は安定、recall は下限より上、スコアの散らばり方も前と同じ: 健康。数字も返す。
    """
    weeks = [week("2026-11-02", 500, 0.82), week("2026-11-09", 600, 0.90), week("2026-11-16", 550, 0.88)]
    shifts = [shift("2026-11-02", 0.01, True), shift("2026-11-09", 0.03), shift("2026-11-16", 0.12)]

    found = drift.judge(weeks, HEALTHY_FLOOR, shifts)

    assert found["degraded"] is False and found["reasons"] == []
    assert found["precision"] == {
        "judged": True, "newest_weeks": [0.90, 0.88], "usual_before": 0.82,
        "below_floor": False, "dropped": False,
    }  # fmt: skip
    assert found["recall"] == {"judged": True, "confirmed_fraud": 300, "value": 0.85, "below_floor": False}
    assert found["score_shift"]["highest_index"] == 0.12 and found["score_shift"]["moved"] is False
    assert (
        found["limits"]["precision_floor"] == PRECISION_MIN and found["limits"]["recall_floor"] == RECALL_MIN
    )


def test_precision_far_under_the_weeks_before_two_weeks_running_is_a_degradation_and_one_week_is_not():
    """0.90 before, then 0.72 and 0.70: degraded, although both are above the floor. One low week: not yet.

    A week with too few judged alerts is not counted on either side.

    それまで 0.90、そのあと 0.72 と 0.70: どちらも下限より上だが、悪化。低い週が1つだけ: まだ悪化ではない。

    判断済みの alert が少なすぎる週は、どちらの側にも数えない。
    """
    before = [week("2026-10-26", 400, 0.90), week("2026-11-02", 500, 0.90)]
    thin = week("2026-11-30", drift.JUDGED_MIN - 1, 0.10)

    twice = drift.judge(
        [*before, week("2026-11-09", 300, 0.72), week("2026-11-16", 300, 0.70), thin], HEALTHY_FLOOR, []
    )
    once = drift.judge(
        [*before, week("2026-11-09", 300, 0.89), week("2026-11-16", 300, 0.70), thin], HEALTHY_FLOOR, []
    )

    assert twice["degraded"] and twice["precision"]["dropped"] and "72.0% and 70.0%" in twice["reasons"][0]
    assert "15 points" in twice["reasons"][0] and twice["precision"]["usual_before"] == 0.90
    assert once["degraded"] is False and once["precision"]["dropped"] is False


def test_floors_and_a_moved_spread_of_scores_each_degrade_the_model_and_are_named():
    """Precision under the floor, recall under the floor, scores spread differently: three reasons.

    precision が下限未満、recall が下限未満、スコアの散らばり方が違う: 理由は3つ。
    """
    weeks = [week("2026-11-09", 300, 0.35), week("2026-11-16", 300, 0.30)]
    below = (2, 0.30, 0.35, True, 250, 0.71, True)
    shifts = [shift("2026-11-02", 0.0, True), shift("2026-11-23", 0.41)]

    found = drift.judge(weeks, below, shifts)

    assert found["degraded"] and len(found["reasons"]) == 3
    assert "under the floor of 40%" in found["reasons"][0] and "30.0% and 35.0%" in found["reasons"][0]
    assert (
        "71.0%" in found["reasons"][1]
        and "80%" in found["reasons"][1]
        and "250 confirmed" in found["reasons"][1]
    )
    assert "2026-11-23" in found["reasons"][2] and "0.41" in found["reasons"][2]
    assert found["precision"]["below_floor"] and found["precision"]["dropped"] is False


def test_weekly_numbers_and_floors_are_counted_from_outcomes_and_lost_fraud_chargebacks(loaded):
    """Every case closed, half as fraud; every fraud chargeback lost: the views count what the tables hold.

    With everything closed as a false alarm, precision is under the floor and the check says so.

    すべてのケースを閉じ、半分を fraud にする。不正のチャージバックは、すべて負けにする:
    view は、表にあるとおりに数える。

    すべてを false alarm として閉じると、precision は下限を下回り、検査がそう言う。
    """
    try:
        loaded.execute(
            "INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'A') ON CONFLICT DO NOTHING"
        )
        loaded.execute(
            "UPDATE cases SET status = 'closed', closed_at = %s, closed_by = 'u-analyst-1', "
            "outcome = CASE WHEN case_id %% 2 = 0 THEN 'fraud' ELSE 'false_alarm' END",
            (NOW,),
        )
        loaded.execute(
            "UPDATE disputes d SET status = 'lost' FROM reason_codes r WHERE r.network = d.network "
            "AND r.reason_code = d.reason_code AND r.category = 'fraud_unauthorised'"
        )
        expected = loaded.execute(
            "SELECT count(*), count(*) FILTER (WHERE c.outcome = 'fraud') "
            "FROM alerts a JOIN cases c USING (case_id)"
        ).fetchone()
        confirmed = loaded.execute(
            "SELECT count(*), count(a.txn_id) FROM disputes d "
            "JOIN reason_codes r USING (network, reason_code) "
            "JOIN transactions t ON t.txn_id = d.txn_id LEFT JOIN alerts a ON a.txn_id = d.txn_id "
            "WHERE r.category = 'fraud_unauthorised'"
        ).fetchone()
        weeks = drift.weekly_quality(loaded)
        mixed = drift.check(loaded)
        loaded.rollback()
        loaded.execute(
            "INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'A') ON CONFLICT DO NOTHING"
        )
        loaded.execute(
            "UPDATE cases SET status = 'closed', closed_at = %s, closed_by = 'u-analyst-1', "
            "outcome = 'false_alarm'",
            (NOW,),
        )
        all_false = drift.check(loaded)
    finally:
        loaded.rollback()

    assert (
        sum(w["judged_alerts"] for w in weeks),
        round(sum(w["judged_alerts"] * w["precision"] for w in weeks)),
    ) == (
        expected[0],
        expected[1],
    )
    assert sum(w["confirmed_fraud"] for w in weeks) == confirmed[0] > 0
    assert (
        mixed["weeks"] == weeks
        and mixed["score_shift"]["weeks"]
        and mixed["precision"]["below_floor"] is False
    )
    assert all_false["degraded"] and all_false["precision"]["below_floor"]
    assert "under the floor of 40%" in all_false["reasons"][0]


def test_floors_in_the_database_view_are_the_quality_gates_floors():
    """The numbers written in the view are the gate's floors and this module's minimums.

    view に書いてある数字は、ゲートの下限と、このモジュールの最小の件数。
    """
    text = (MIGRATIONS / "0022_model_quality_views.sql").read_text(encoding="utf-8")
    view = text[
        text.index("CREATE VIEW metrics.model_quality_floor") : text.index(
            "CREATE VIEW metrics.scores_by_week"
        )
    ]

    assert re.findall(r"max\(alert_precision\) < ([0-9.]+)", view) == [f"{PRECISION_MIN:.2f}"]
    assert re.findall(r"month\.confirmed_fraud < ([0-9.]+)", view) == [f"{RECALL_MIN:.2f}"]
    assert re.findall(r"judged_alerts >= (\d+)", view) == [str(drift.JUDGED_MIN)]
    assert re.findall(r"month\.confirmed_fraud >= (\d+)", view) == [str(drift.CONFIRMED_MIN)]
    assert f"least(width_bucket(s.score, 0, 1, {drift.STEPS}), {drift.STEPS})" in text
