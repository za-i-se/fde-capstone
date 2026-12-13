"""Merchant refund monitoring on the small dataset, against the scenarios that were planted.

小さいデータセットでの、加盟店の返金の監視のテスト。仕込んだシナリオと照らし合わせる。
"""

import json

from datagen.config import GenConfig
from datagen.policies import POLICY_VALUES
from riskcopilot.monitoring import merchants
from riskcopilot.monitoring.merchants import NO_FINDING, OPERATIONAL, REFUND_ABUSE, profile, refund_analysis


def test_thresholds_are_those_of_the_policies():
    """The numbers the analysis uses equal the numbers POL-015 and POL-016 state.

    分析が使う数字は、POL-015 と POL-016 が述べている数字と等しい。
    """
    assert merchants.REFUND_RATE_WINDOW_DAYS == POLICY_VALUES["refund_rate_window_days"]
    assert merchants.REFUND_RATE_RATIO == POLICY_VALUES["refund_rate_ratio"]
    assert merchants.REFUND_RATE_MIN_REFUNDS == POLICY_VALUES["refund_rate_min_refunds"]
    assert merchants.REFUND_ABUSE_REFUNDS == POLICY_VALUES["refund_abuse_refunds"]
    assert merchants.REFUND_ABUSE_DAYS == POLICY_VALUES["refund_abuse_days"]


def test_refund_counts_equal_the_labels_and_the_planted_scenarios_are_told_apart(loaded, out, monkeypatch):
    """The counts equal what the generator measured, and the two planted merchants are told apart.

    The small dataset holds 10 refunds in the last week at the merchant with the delivery problem.
    That is below the 20 the policy asks for, so with the policy's number the finding is "below
    the threshold"; with the minimum lowered to 10 the same data is an operational issue. No
    other merchant is flagged either way.

    件数は、生成器が測った値と等しく、仕込んだ2つの加盟店は、そのとおりに判定される。

    小さいデータセットでは、配送の問題のある加盟店の直近1週間の返金は 10 件。
    ポリシーが求める 20 件に届かないので、ポリシーの数字のままでは「しきい値未満」になる。
    最小の件数を 10 に下げると、同じデータが「運用の問題」になる。
    どちらの場合も、ほかの加盟店は判定されない。
    """
    scenarios = json.loads((out / "labels" / "merchant_scenarios.json").read_text(encoding="utf-8"))
    by_scenario = {scenario["scenario"]: merchant_id for merchant_id, scenario in scenarios.items()}
    spike_id, abuse_id = by_scenario["operational_issue"], by_scenario["refund_abuse"]
    now = GenConfig.small().demo_now
    everyone = [row[0] for row in loaded.execute("SELECT merchant_id FROM merchants").fetchall()]

    def findings() -> dict[str, str]:
        """The cause of every merchant that has one. / 原因が付いた加盟店と、その原因。"""
        causes = {merchant_id: refund_analysis(loaded, merchant_id, now).cause for merchant_id in everyone}
        return {merchant_id: cause for merchant_id, cause in causes.items() if cause != NO_FINDING}

    spike, label = refund_analysis(loaded, spike_id, now), scenarios[spike_id]
    assert (spike.recent_purchases, spike.recent_refunds) == (
        label["last_days"]["purchases"], label["last_days"]["refunds"],
    )  # fmt: skip
    assert (spike.earlier_purchases, spike.earlier_refunds) == (
        label["before"]["purchases"], label["before"]["refunds"],
    )  # fmt: skip
    assert spike.ratio == label["ratio"] >= merchants.REFUND_RATE_RATIO
    assert not spike.above_review_threshold and "below the review threshold" in spike.explanation[-1]
    assert findings() == {abuse_id: REFUND_ABUSE}
    abuse = refund_analysis(loaded, abuse_id, now)
    assert abuse.repeat_customers > 0 and "POL-016" in " ".join(abuse.explanation)

    monkeypatch.setattr(merchants, "REFUND_RATE_MIN_REFUNDS", spike.recent_refunds)
    assert findings() == {abuse_id: REFUND_ABUSE, spike_id: OPERATIONAL}
    lowered = refund_analysis(loaded, spike_id, now)
    assert lowered.refunded_customers / lowered.recent_refunds >= merchants.SPREAD_SHARE
    assert "POL-015" in " ".join(lowered.explanation)


def test_profile_holds_no_clear_value_and_is_none_for_an_unknown_merchant(loaded):
    """The profile names the settlement account by its token. / プロフィールは、精算口座をトークンで示す。"""
    now = loaded.execute("SELECT max(occurred_at) FROM transactions").fetchone()[0]
    merchant_id = loaded.execute("SELECT min(merchant_id) FROM merchants").fetchone()[0]
    found = profile(loaded, merchant_id, now)
    assert (
        found["settlement_account_token"].startswith("ACC_")
        and found["refunds"]["merchant_id"] == merchant_id
    )
    assert profile(loaded, "M-00000", now) is None
