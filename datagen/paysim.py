"""The public base: PaySim (Kaggle, ealaxi/paysim1), or a stand-in with the same columns.

Only five PaySim columns are used. The balance columns are deliberately dropped: a payment
gateway does not know the payer's account balance, and in PaySim the balances give the fraud
label away almost perfectly.

土台にする公開データ: PaySim（Kaggle の ealaxi/paysim1）、または同じ列を持つ代用データ。

PaySim の列は5つだけ使う。残高の列はわざと捨てている。決済ゲートウェイは支払う人の
口座残高を知らないうえ、PaySim では残高を見ると不正かどうかがほぼ完全に分かってしまうため。
"""

from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["step", "type", "amount", "nameDest", "isFraud"]
TYPE_SHARE = {"CASH_OUT": 0.35, "PAYMENT": 0.34, "CASH_IN": 0.22, "TRANSFER": 0.08, "DEBIT": 0.01}


def load_paysim(path: Path) -> pd.DataFrame:
    """Read the real PaySim file (6.3 million rows, about 470 MB).

    本物の PaySim のファイルを読む（636 万行、約 470 MB）。
    """
    return pd.read_csv(path, usecols=COLUMNS, dtype={"step": "int32", "isFraud": "int8"})


def synthetic_base(n_rows: int, seed: int, fraud_rate: float = 0.03) -> pd.DataFrame:
    """A PaySim-shaped base for tests and CI, where the Kaggle file is not available.

    It mimics the structure that matters: hourly steps, the five types, and fraud that appears
    only as a TRANSFER followed by a CASH_OUT of the same amount in the same step.

    テストと CI 用の、PaySim と同じ形の土台。Kaggle のファイルがない場所で使う。

    大事な構造だけをまねる: 1時間刻みのステップ、5つの種類、そして不正は
    「TRANSFER のあと、同じステップに同じ金額の CASH_OUT」という形でだけ現れること。
    """
    rng = np.random.default_rng(seed)
    n_pairs = int(n_rows * fraud_rate / 2)
    n_legit = n_rows - 2 * n_pairs

    legit = pd.DataFrame(
        {
            "step": rng.integers(1, 744, n_legit),
            "type": rng.choice(list(TYPE_SHARE), n_legit, p=list(TYPE_SHARE.values())),
            "amount": np.round(rng.lognormal(mean=10.5, sigma=1.4, size=n_legit), 2),
            "isFraud": 0,
        }
    )
    pair_step = rng.integers(1, 744, n_pairs)
    pair_amount = np.round(rng.lognormal(mean=12.5, sigma=1.2, size=n_pairs), 2)
    fraud = pd.DataFrame(
        {
            "step": np.repeat(pair_step, 2),
            "type": np.tile(["TRANSFER", "CASH_OUT"], n_pairs),
            "amount": np.repeat(pair_amount, 2),
            "isFraud": 1,
        }
    )
    base = pd.concat([legit, fraud], ignore_index=True)
    is_payment = base["type"] == "PAYMENT"
    dest_number = rng.integers(10**8, 10**10, len(base)).astype(str)
    base["nameDest"] = np.where(is_payment, "M", "C") + dest_number
    return base.astype({"step": "int32", "isFraud": "int8"})[COLUMNS]
