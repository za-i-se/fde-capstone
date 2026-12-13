"""Scoring without a database: features from the history, rules, the model file and reason codes.

データベースを使わない採点のテスト: 履歴から作る特徴量、ルール、モデルのファイル、理由コード。
"""

import json
import math
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from datagen.policies import POLICY_VALUES
from riskcopilot.models import TransactionEvent
from riskcopilot.scoring import rules
from riskcopilot.scoring.features import DeclineHistory, FeatureState
from riskcopilot.scoring.model import MODEL_FILE, LinearModel
from riskcopilot.scoring.scorer import FEATURE_CODES, NO_SIGNAL, REASONS, RULE_SCORE, Scorer

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def token(kind: str, number: int) -> str:
    """A well-formed test token of the given kind, different for every number.

    指定した種類の、形の正しいテスト用のトークン。番号ごとに違うものになる。
    """
    letters = "abcdefghijklmnopqrstuvwxyz234567"
    body = "".join(letters[(number >> (5 * i)) & 31] for i in range(16))
    return f"{kind}_{body}"


def txn(number: int, minutes: float = 0, **changes) -> TransactionEvent:
    """A card payment by customer 1 on device 1 from subnet 1, `minutes` after the start.

    Keyword arguments replace fields; `customer`, `device`, `subnet` and `beneficiary` take a number.

    顧客1が、端末1・サブネット1から行ったカードの支払い。開始から `minutes` 分後。

    キーワード引数で項目を置き換える。`customer`・`device`・`subnet`・`beneficiary` は番号で渡す。
    """
    customer = changes.pop("customer", 1)
    beneficiary = changes.pop("beneficiary", None)
    fields = {
        "txn_id": f"T-{number:07d}",
        "occurred_at": START + timedelta(minutes=minutes),
        "amount": Decimal("1200.00"),
        "currency": "INR",
        "payment_method": "card",
        "txn_type": "payment",
        "txn_kind": "purchase",
        "card_token": token("PAN", customer),
        "card_bin": "422605",
        "customer_ref": f"CUST-{customer:08d}",
        "merchant_id": "M-20025",
        "device_token": token("DEV", changes.pop("device", 1)),
        "ip_token": token("IP", 1),
        "subnet_token": token("NET", changes.pop("subnet", 1)),
        "beneficiary_token": token("ACC", beneficiary) if beneficiary else None,
        "channel": "stream",
    }
    return TransactionEvent(**(fields | changes))


def seen(*events: TransactionEvent, declines: DeclineHistory | None = None) -> FeatureState:
    """A feature state that has observed the given events in order.

    渡したイベントを順番に見たあとの、特徴量の履歴。
    """
    state = FeatureState(declines)
    for event in events:
        state.observe(event)
    return state


def test_features_describe_a_transaction_without_knowing_it_or_the_future():
    """Computing features changes nothing, and a transaction is not part of its own history.

    特徴量を計算しても何も変わらない。取引は、自分自身の履歴には入らない。
    """
    state = FeatureState()
    first = txn(1)

    before = state.features(first)
    again = state.features(first)
    state.observe(first)
    after = state.features(txn(2, minutes=1))

    assert before == again
    assert (before["first_txn"], before["customer_prior_txns"], before["same_amount_10m"]) == (1, 0, 0)
    assert (after["first_txn"], after["customer_prior_txns"], after["same_amount_10m"]) == (0, 1, 1)


def test_same_amount_counts_only_within_ten_minutes_and_for_the_same_customer():
    """The repeat-amount signal needs the same customer, the same amount and at most ten minutes.

    同じ金額の繰り返しの手がかりは、同じ顧客・同じ金額・10 分以内、がそろったときだけ立つ。
    """
    state = seen(txn(1))

    assert state.features(txn(2, minutes=9))["same_amount_10m"] == 1
    assert state.features(txn(2, minutes=11))["same_amount_10m"] == 0
    assert state.features(txn(2, minutes=1, amount=Decimal("1200.01")))["same_amount_10m"] == 0
    assert state.features(txn(2, minutes=1, customer=2))["same_amount_10m"] == 0


def test_new_device_and_network_are_judged_against_the_customers_own_past():
    """A device is "new" only for a customer who has a history and never used it.

    端末が「新しい」のは、履歴のある顧客が、それを一度も使ったことがない場合だけ。
    """
    state = seen(txn(1))

    assert state.features(txn(2, minutes=5))["new_device"] == 0
    assert state.features(txn(2, minutes=5, device=2, subnet=2))["new_device"] == 1
    assert state.features(txn(2, minutes=5, device=2, subnet=2))["new_subnet"] == 1
    assert state.features(txn(2, minutes=5, customer=9, device=2))["new_device"] == 0


def test_device_shared_by_many_customers_is_counted_over_seven_days():
    """Customers on one device are counted within the window, and forgotten after it.

    1台の端末を使った顧客は、期間の中だけで数える。期間を過ぎたものは忘れる。
    """
    events = [txn(n, minutes=n, customer=n) for n in range(1, 4)]
    state = seen(*events)

    soon = state.features(txn(9, minutes=60, customer=4))
    late = state.features(txn(9, minutes=8 * 24 * 60, customer=4))

    assert soon["device_customers_7d"] == 4
    assert soon["log_device_cards_7d"] == pytest.approx(math.log1p(3))
    assert late["device_customers_7d"] == 1


def test_receiving_account_counts_its_senders():
    """A receiving account that several customers paid is seen as such by the next sender.

    何人もの顧客が送金した受け取り口座は、次の送金者から見て、そのとおりに見える。
    """
    events = [
        txn(n, minutes=n, customer=n, device=n, subnet=n, beneficiary=7, txn_type="transfer")
        for n in range(1, 4)
    ]
    state = seen(*events)
    features = state.features(
        txn(9, minutes=30, customer=4, device=4, subnet=4, beneficiary=7, txn_type="transfer")
    )

    assert features["beneficiary_senders_7d"] == 4
    assert features["new_beneficiary"] == 1
    assert features["out_new_beneficiary_amount"] == pytest.approx(features["log_amount"])
    assert state.features(txn(10, minutes=31))["beneficiary_senders_7d"] == 0


def test_declines_are_counted_in_the_half_hour_before_the_transaction():
    """Declined payments from the device or subnet count for thirty minutes, and not from the future.

    端末やサブネットからの拒否は、30 分のあいだ数える。未来の拒否は数えない。
    """
    declines = DeclineHistory()
    start = START.timestamp()
    for second in range(25):
        declines.add(start + second, token("DEV", 5), token("NET", 1))
    declines.add(start + 3600, token("DEV", 1), token("NET", 1))
    state = FeatureState(declines)

    features = state.features(txn(1, minutes=10))
    later = state.features(txn(1, minutes=45))

    assert (features["device_declines_30m"], features["subnet_declines_30m"]) == (0, 25)
    assert later["subnet_declines_30m"] == 0


def test_each_rule_fires_at_its_threshold_and_not_below():
    """The four rules, each just below and at its threshold.

    4つのルールを、それぞれ、しきい値の直前とちょうどで確かめる。
    """
    quiet = FeatureState().features(txn(1))

    assert rules.fired(quiet) == []
    assert rules.fired(quiet | {"same_amount_10m": 1}) == ["R_REPEAT_AMOUNT"]
    assert rules.fired(quiet | {"subnet_declines_30m": 19}) == []
    assert rules.fired(quiet | {"subnet_declines_30m": 20}) == ["R_CARD_TESTING"]
    assert rules.fired(quiet | {"device_declines_30m": 20}) == ["R_CARD_TESTING"]
    mule = {"is_transfer": 1, "new_beneficiary": 1, "beneficiary_senders_7d": 8}
    assert rules.fired(quiet | mule | {"beneficiary_senders_7d": 7}) == []
    assert rules.fired(quiet | mule) == ["R_MULE_BENEFICIARY"]
    assert rules.fired(quiet | mule | {"new_beneficiary": 0}) == []
    assert rules.fired(quiet | mule | {"is_transfer": 0}) == []
    assert rules.fired(quiet | {"device_customers_7d": 3}) == []
    assert rules.fired(quiet | {"device_customers_7d": 4}) == ["R_SHARED_DEVICE"]


def test_family_device_and_office_network_do_not_fire_a_rule():
    """Two people on one device, and forty customers behind one office network, are not fraud signals.

    1台の端末を2人で使うことも、1つのオフィスのネットワークに 40 人がいることも、不正の手がかりではない。
    """
    family = seen(txn(1, customer=1))
    office = seen(*[txn(n, minutes=n, customer=n, device=n) for n in range(1, 41)])

    assert rules.fired(family.features(txn(2, minutes=5, customer=2))) == []
    assert rules.fired(office.features(txn(99, minutes=50, customer=41, device=41))) == []


def test_card_testing_thresholds_are_the_ones_the_policy_states():
    """The numbers the code uses for card testing equal the numbers printed in policy POL-014.

    カードテストについてコードが使う数字は、ポリシー POL-014 に印刷されている数字と同じ。
    """
    assert rules.CARD_TESTING_DECLINES == POLICY_VALUES["card_testing_declines"]
    assert rules.CARD_TESTING_WINDOW_MINUTES == POLICY_VALUES["card_testing_window_minutes"]


def test_packaged_model_loads_and_its_thresholds_match_the_policy():
    """The model file in the package is well formed, and its alert bands are those of policy POL-013.

    パッケージに入っているモデルのファイルは形が正しく、アラートの区分はポリシー POL-013 のものと同じ。
    """
    model = LinearModel.load()

    assert len(model.features) == len(model.weights) == len(model.means) == len(model.scales)
    assert set(model.features) <= set(FeatureState().features(txn(1)))
    assert set(model.features) <= set(FEATURE_CODES)
    assert (model.review_threshold, model.high_threshold) == (
        POLICY_VALUES["score_review"],
        POLICY_VALUES["score_high"],
    )


def test_contributions_and_intercept_add_up_to_the_score():
    """The shares the model reports are exact: together with the intercept they give the probability.

    モデルが報告する寄与は正確: 切片と合わせると、確率そのものになる。
    """
    model = LinearModel.load()
    features = seen(txn(1)).features(txn(2, minutes=3, device=2, subnet=2))

    probability, contributions = model.explain(features)
    log_odds = model.intercept + sum(contributions.values())

    assert set(contributions) == set(model.features)
    assert probability == pytest.approx(1 / (1 + math.exp(-log_odds)))


@pytest.mark.parametrize(
    "change",
    [
        {"weights": [1.0]},
        {"scales": [1.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0]},
        {"thresholds": {"review": 0.9, "high": 0.7}},
        {"features": []},
    ],
)
def test_inconsistent_model_file_is_refused(tmp_path, change):
    """A model file with lists of different lengths, a zero scale or thresholds out of order is refused.

    リストの長さが違う、ばらつきがゼロ、しきい値の順番がおかしい、というモデルのファイルは拒否する。
    """
    broken = json.loads(MODEL_FILE.read_text()) | change
    path = tmp_path / "model.json"
    path.write_text(json.dumps(broken))

    with pytest.raises(ValueError, match="model file|scale|thresholds"):
        LinearModel.load(path)


def test_score_always_has_a_reason_and_a_quiet_transaction_says_so():
    """A transaction with nothing unusual gets a low score and the code that says nothing raises it.

    変わったところのない取引は、低いスコアと、「リスクを上げるものがない」というコードを受け取る。
    """
    scorer = Scorer(LinearModel.load(), FeatureState())
    scorer.observe(txn(1, amount=Decimal("250.00"), txn_type="cash_in"))
    score = scorer.score(txn(2, minutes=600, amount=Decimal("300.00"), txn_type="cash_in"))

    assert score.band == "none"
    assert score.reason_codes == (NO_SIGNAL,)
    assert score.score < 0.1
    assert score.model_version == LinearModel.load().version


def test_rule_lifts_the_score_and_its_code_comes_first():
    """When a rule fires, the score is at least the rule score, the band is high, the rule leads the reasons.

    ルールが発火すると、スコアはルールの値以上になり、区分は「高」になり、理由の先頭にルールが来る。
    """
    scorer = Scorer(LinearModel.load(), FeatureState())
    first = txn(1)
    scorer.observe(first)
    score = scorer.score(txn(2, minutes=2))

    assert score.score >= RULE_SCORE
    assert score.band == "high"
    assert score.reason_codes[0] == "R_REPEAT_AMOUNT"
    assert len(score.reason_codes) == len(set(score.reason_codes))
    assert score.features["same_amount_10m"] == 1
    assert all(value != 0 for value in score.features.values())


def test_every_reason_code_has_a_description_for_people():
    """Each code a score can carry is explained in words.

    スコアに付きうるコードには、すべて言葉の説明がある。
    """
    codes = {rule.code for rule in rules.RULES} | set(FEATURE_CODES.values()) | {NO_SIGNAL}

    assert codes == set(REASONS)
    assert all(len(text) > 10 for text in REASONS.values())


def test_scoring_loads_no_llm_language_model_or_ingestion_code():
    """The scoring path does not depend on an LLM: none of that code is even loaded (NFR-07).

    Scoring is computed with the standard library; scikit-learn is not loaded either. The only
    protection code the worker loads is the pattern rules that blank values in its own log lines
    (they need no key); the Presidio detector and the ingestion code are not loaded.

    採点の経路は LLM に依存しない: そのコードは、読み込まれてさえいない（NFR-07）。

    採点は標準ライブラリだけで計算する。scikit-learn も読み込まれない。ワーカーが読み込む保護のコードは、
    自分のログの行で値を伏せるためのパターンの規則だけ（鍵は要らない）。Presidio の検出の部品と、
    取り込みのコードは読み込まれない。
    """
    forbidden = ("litellm", "openai", "anthropic", "presidio_analyzer", "spacy", "sklearn", "numpy")
    code = (
        "import sys, riskcopilot.worker, riskcopilot.scoring.rescore; "
        f"print(sorted(m for m in sys.modules if m.split('.')[0] in {forbidden!r} "
        "or m.startswith('riskcopilot.ingestion') or m == 'riskcopilot.protection.presidio_detector'))"
    )
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded.stdout.strip() == "[]"


def test_reason_names_only_what_is_present_in_the_transaction():
    """A card payment without a receiving account is never explained by "new receiving account".

    The model gives a positive share to the absence of some features; such a share is not a reason.

    受け取り口座のないカードの支払いが、「新しい受け取り口座」で説明されることはない。

    モデルは、ある特徴量が「ない」ことにも正の寄与を与える。そういう寄与は、理由にはしない。
    """
    scorer = Scorer(LinearModel.load(), FeatureState())
    score = scorer.score(txn(1, amount=Decimal("300.00")))

    assert "M_NEW_BENEFICIARY" not in score.reason_codes
    assert "M_REPEATED_AMOUNT" not in score.reason_codes
    assert score.reason_codes
