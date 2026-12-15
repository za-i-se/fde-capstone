"""Rules: known fraud patterns that must raise an alert whatever the model thinks.

A model learns from the past. A pattern that was not in its training data (a card-testing burst
that starts tonight) gets a low score from it. A rule states such a pattern outright, so that it
is caught from the first event. Each rule looks only at the features of one transaction.

The numbers here are the application's thresholds. Those that a policy states (card testing,
POL-014) must equal the policy's numbers; a test compares them.

ルール: モデルがどう判断しても、必ずアラートにすべき既知の不正の手口。

モデルは過去から学ぶ。訓練データになかった手口（今夜始まったカードテストの連続攻撃）には、
低いスコアを付けてしまう。ルールは、そういう手口をはっきり書いておくもので、最初の1件から拾える。
どのルールも、取引1件の特徴量だけを見る。

ここの数字は、アプリのしきい値。ポリシーが定めているもの（カードテスト、POL-014）は、
ポリシーの数字と同じでなければならない。テストで比べる。
"""

from collections.abc import Callable
from dataclasses import dataclass

# The same customer sending the same amount again within this many minutes.
# Widened from 10 to 60 after a customer was charged twice 40 minutes apart and nothing was raised.
# 同じ顧客が、この分数のうちに、同じ金額をもう一度送る。
# 10 分から 60 分に広げた: ある顧客が 40 分おいて2回請求されたのに、何も検知されなかったため。
REPEAT_AMOUNT_MINUTES = 60
# Card testing (POL-014): this many declined payments from one device or subnet in the window.
# カードテスト（POL-014）: この時間内に、1つの端末かサブネットから、この件数の拒否。
CARD_TESTING_DECLINES = 20
CARD_TESTING_WINDOW_MINUTES = 30
# A transfer to a receiving account that is new to the customer and that this many customers paid
# within the window. In the training period, 99% of legitimate receiving accounts had at most 5
# senders in a week; at 8, the rule was right 99 times in 100 (docs/evidence/scoring-evaluation.json).
# その顧客にとって初めての受け取り口座への送金で、この期間に、この人数の顧客がその口座に送金している。
# 訓練の期間では、正当な受け取り口座の 99% は、1週間の送金者が 5 人以下だった。8 人にすると、
# このルールは 100 回のうち 99 回正しかった（docs/evidence/scoring-evaluation.json）。
MULE_SENDERS = 8
MULE_WINDOW_DAYS = 7
# One device used by this many customers within the window. A family device (two people) stays below.
# この期間に、1台の端末を使った顧客の数。家族の端末（2人）は、これに届かない。
SHARED_DEVICE_CUSTOMERS = 4
SHARED_DEVICE_WINDOW_DAYS = 7


@dataclass(frozen=True)
class Rule:
    """One rule: its reason code, what it means, and the test on a transaction's features.

    ルール1つ: 理由コード、その意味、取引の特徴量に対する判定。
    """

    code: str
    description: str
    applies: Callable[[dict[str, float]], bool]


RULES = [
    Rule(
        "R_REPEAT_AMOUNT",
        f"The same customer sent the same amount within {REPEAT_AMOUNT_MINUTES} minutes",
        lambda f: f["same_amount_10m"] == 1,
    ),
    Rule(
        "R_CARD_TESTING",
        f"{CARD_TESTING_DECLINES} or more declined payments from this device or subnet "
        f"in {CARD_TESTING_WINDOW_MINUTES} minutes",
        lambda f: max(f["device_declines_30m"], f["subnet_declines_30m"]) >= CARD_TESTING_DECLINES,
    ),
    Rule(
        "R_MULE_BENEFICIARY",
        f"A transfer to a receiving account new to this customer that {MULE_SENDERS} or more customers "
        f"paid in {MULE_WINDOW_DAYS} days",
        lambda f: (
            f["is_transfer"] == 1
            and f["new_beneficiary"] == 1
            and f["beneficiary_senders_7d"] >= MULE_SENDERS
        ),
    ),
    Rule(
        "R_SHARED_DEVICE",
        f"One device used by {SHARED_DEVICE_CUSTOMERS} or more customers in {SHARED_DEVICE_WINDOW_DAYS} days",
        lambda f: f["device_customers_7d"] >= SHARED_DEVICE_CUSTOMERS,
    ),
]


def fired(features: dict[str, float]) -> list[str]:
    """The codes of the rules that apply to a transaction with these features, in the order above.

    この特徴量を持つ取引に当てはまるルールのコードを、上の順番で返す。
    """
    return [rule.code for rule in RULES if rule.applies(features)]
