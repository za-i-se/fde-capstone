"""The scorer: one transaction in, one score with reason codes out.

    features  ->  rules (known patterns)        \\
              ->  model (probability, shares)    >  score, band, reason codes

The score is the larger of the model's probability and, if a rule fired, the fixed rule score.
The reason codes are the codes of the rules that fired, followed by the model features that
pushed the probability up the most. A score never leaves here without a reason code: when nothing
raises the risk, the code says exactly that.

採点の部品: 取引を1件受け取り、理由コードつきのスコアを1つ返す。

スコアは、モデルの確率と、ルールが発火したときの決まった値の、大きいほう。
理由コードは、発火したルールのコードと、それに続けて、確率をいちばん押し上げたモデルの特徴量。
理由コードのないスコアが、ここから出ていくことはない。リスクを上げるものが何もないときは、
そのとおりのコードを付ける。
"""

from dataclasses import dataclass

from riskcopilot.models import TransactionEvent
from riskcopilot.scoring.features import FeatureState
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.rules import RULES, fired

# The score given when a rule fired. It is above every "high" threshold a model file may hold.
# ルールが発火したときに付けるスコア。モデルのファイルが持ちうる、どの「高」のしきい値よりも上。
RULE_SCORE = 0.95
# How many model features are named as reasons, and how large a share (in log-odds) one needs.
# 理由として挙げるモデルの特徴量の数と、挙げるのに必要な寄与の大きさ（対数オッズ）。
MODEL_REASONS = 3
MIN_CONTRIBUTION = 0.25
NO_SIGNAL = "M_NO_RISK_SIGNAL"
# The reason code of each model feature. Several features can share one code.
# モデルの特徴量ごとの理由コード。いくつかの特徴量が、同じコードを共有することがある。
FEATURE_CODES = {
    "log_amount": "M_HIGH_AMOUNT",
    "log_amount_ratio": "M_UNUSUAL_AMOUNT_FOR_CUSTOMER",
    "is_transfer": "M_TRANSACTION_TYPE",
    "is_cash_out": "M_TRANSACTION_TYPE",
    "is_payment": "M_TRANSACTION_TYPE",
    "is_refund": "M_TRANSACTION_TYPE",
    "customer_prior_txns": "M_CUSTOMER_HISTORY",
    "first_txn": "M_FIRST_TRANSACTION",
    "new_device": "M_NEW_DEVICE",
    "new_device_amount": "M_NEW_DEVICE",
    "new_subnet": "M_NEW_NETWORK",
    "new_subnet_amount": "M_NEW_NETWORK",
    "new_beneficiary": "M_NEW_BENEFICIARY",
    "out_new_beneficiary_amount": "M_NEW_BENEFICIARY",
    "same_amount_10m": "M_REPEATED_AMOUNT",
    "log_device_customers_7d": "M_DEVICE_SHARED",
    "log_device_cards_7d": "M_DEVICE_MANY_CARDS",
    "log_subnet_customers_24h": "M_NETWORK_SHARED",
    "log_subnet_txns_30m": "M_NETWORK_BURST",
    "log_beneficiary_senders_7d": "M_BENEFICIARY_MANY_SENDERS",
    "log_card_range_txns_30m": "M_CARD_RANGE_BURST",
    "log_device_declines_30m": "M_DECLINES_FROM_DEVICE",
    "log_subnet_declines_30m": "M_DECLINES_FROM_NETWORK",
}
# What each reason code means, for people. Rules bring their own description.
# 理由コードそれぞれの、人に向けた意味。ルールは、自分の説明を持っている。
REASONS = {rule.code: rule.description for rule in RULES} | {
    "M_HIGH_AMOUNT": "The amount is high",
    "M_UNUSUAL_AMOUNT_FOR_CUSTOMER": "The amount is unusual for this customer",
    "M_TRANSACTION_TYPE": "This type of transaction carries more risk",
    "M_CUSTOMER_HISTORY": "The customer's history is short or unusual",
    "M_FIRST_TRANSACTION": "This is the customer's first transaction",
    "M_NEW_DEVICE": "The customer has not used this device before",
    "M_NEW_NETWORK": "The customer has not used this network before",
    "M_NEW_BENEFICIARY": "The customer has not paid this receiving account before",
    "M_REPEATED_AMOUNT": "The same amount was sent again within minutes",
    "M_DEVICE_SHARED": "Several customers used this device",
    "M_DEVICE_MANY_CARDS": "Many cards were used on this device",
    "M_NETWORK_SHARED": "Many customers used this network in the last day",
    "M_NETWORK_BURST": "Many transactions came from this network in the last minutes",
    "M_BENEFICIARY_MANY_SENDERS": "Many customers paid this receiving account",
    "M_CARD_RANGE_BURST": "Many transactions came from this card range in the last minutes",
    "M_DECLINES_FROM_DEVICE": "Payments from this device were declined in the last minutes",
    "M_DECLINES_FROM_NETWORK": "Payments from this network were declined in the last minutes",
    NO_SIGNAL: "Nothing about this transaction raises its risk",
}


@dataclass(frozen=True)
class Score:
    """The result of scoring one transaction.

    `band` is "none", "review" or "high"; anything but "none" becomes an alert. `features` holds
    the features that were not zero, for the record of how the score came about.

    取引1件を採点した結果。

    `band` は "none"・"review"・"high" のどれか。"none" 以外は、アラートになる。`features` には、
    ゼロでなかった特徴量が入る。スコアがどう決まったかの記録になる。
    """

    score: float
    band: str
    reason_codes: tuple[str, ...]
    model_score: float
    model_version: str
    features: dict[str, float]


class Scorer:
    """Scores transactions with a model, the rules and the history of what came before.

    モデル、ルール、それまでの履歴を使って、取引を採点する。
    """

    def __init__(self, model: LinearModel, state: FeatureState) -> None:
        """Take the model and the feature state to work with.

        使うモデルと、特徴量の履歴を受け取る。
        """
        self.model = model
        self.state = state

    def score(self, event: TransactionEvent) -> Score:
        """Score one transaction from the history before it. The history is not changed.

        Call `observe` afterwards, once the transaction is safely stored.

        取引1件を、それより前の履歴から採点する。履歴は変えない。

        取引を確実に保存できたら、そのあとで `observe` を呼ぶ。
        """
        features = self.state.features(event)
        probability, contributions = self.model.explain(features)
        rule_codes = fired(features)
        score = max(probability, RULE_SCORE) if rule_codes else probability
        # A feature is named as a reason only when it is there: its value is above the average and
        # a higher value raises the score. A share that is positive merely because something is
        # absent ("no new receiving account", with a negative weight) would name the wrong reason.
        # 特徴量を理由として挙げるのは、それが実際にある場合だけ: 値が平均より高く、値が高いほど
        # スコアが上がるもの。何かが「ない」ことで寄与が正になっただけのもの（重みが負で、
        # 「新しい受け取り口座がない」など）を挙げると、間違った理由を示すことになる。
        raising = {
            name
            for name, mean, weight in zip(
                self.model.features, self.model.means, self.model.weights, strict=True
            )
            if weight > 0 and features[name] > mean
        }
        strongest = sorted(contributions.items(), key=lambda item: item[1], reverse=True)
        model_codes = [
            FEATURE_CODES[name] for name, share in strongest if share >= MIN_CONTRIBUTION and name in raising
        ]
        codes = list(dict.fromkeys([*rule_codes, *model_codes[:MODEL_REASONS]])) or [NO_SIGNAL]
        if score >= self.model.high_threshold:
            band = "high"
        elif score >= self.model.review_threshold:
            band = "review"
        else:
            band = "none"
        kept = {name: round(value, 4) for name, value in features.items() if value}
        return Score(round(score, 6), band, tuple(codes), round(probability, 6), self.model.version, kept)

    def observe(self, event: TransactionEvent) -> None:
        """Add a stored transaction to the history that later transactions are scored against.

        保存した取引を、あとの取引の採点に使う履歴に足す。
        """
        self.state.observe(event)
