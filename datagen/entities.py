"""Synthetic customers, merchants and beneficiary accounts. Nothing here is a real person or card.

合成の顧客、加盟店、受け取り口座。実在の人物やカードは1つも含まない。
"""

import numpy as np
import pandas as pd
from faker import Faker

# Made-up BINs (first six digits of a card number). 459910-459912 are adjacent on purpose:
# the card-testing ring (R2) draws from that range, and ordinary customers use 459910 too,
# so the BIN alone does not give the ring away.
# 架空の BIN（カード番号の先頭6桁）。459910〜459912 はわざと隣り合わせにしてある。
# カードテストのグループ（R2）はこの範囲から引き、普通の顧客も 459910 を使うので、
# BIN だけではグループだと分からない。
BINS = (
    "400131", "411872", "422605", "431940", "440218", "459910", "462733", "471506", "486092", "493357",
    "510284", "521639", "532071", "540915", "553468", "607412", "608830", "652155", "653904", "817209",
)  # fmt: skip
RING_BIN_RANGE = ("459910", "459911", "459912")
UPI_HANDLES = ("upibank", "paywave", "okpay", "quickupi")
BANK_CODES = ("FDEB", "NIRB", "SAHB", "KAVB", "PRJB")
MERCHANT_CATEGORIES = (
    "electronics", "fashion", "groceries", "travel", "food_delivery", "gaming",
    "money_transfer", "utilities", "education", "pharmacy",
)  # fmt: skip
# Invented names that cannot collide with a Faker name, so a leak test can search for them.
# Faker の名前と重ならない架空の名前。漏えいテストがこの名前で検索できる。
CANARY_FIRST = ("Zephyrine", "Quillon", "Thandiwex", "Oberyx", "Ilvermore", "Caspenna")
CANARY_LAST = ("Quillfeather", "Vantongeren", "Brackenhollow", "Mossgrave", "Lindqvarn")


def luhn_check_digit(first_15: str) -> str:
    """The 16th digit that makes a card number pass the Luhn check.

    カード番号が Luhn 検査を通るようにする 16 桁目の数字。
    """
    total = 0
    for position, char in enumerate(reversed(first_15)):
        digit = int(char)
        # These digits are doubled once the check digit is appended
        # 検査数字を足したあとに2倍される桁
        if position % 2 == 0:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return str((10 - total % 10) % 10)


def is_luhn_valid(card_number: str) -> bool:
    """True if `card_number` is all digits and its last digit is the correct Luhn check digit.

    Example: "4111111111111111" -> True, "4111111111111112" -> False.

    `card_number` が数字だけで、最後の桁が正しい Luhn の検査数字なら True。

    例: "4111111111111111" → True、"4111111111111112" → False。
    """
    return card_number.isdigit() and luhn_check_digit(card_number[:-1]) == card_number[-1]


def make_pan(rng: np.random.Generator, bin6: str, account: int | None = None) -> str:
    """A 16-digit card number: BIN + nine account digits + Luhn check digit.

    `account` fixes the nine account digits; the card-testing ring uses it to make adjacent numbers.

    16 桁のカード番号: BIN + 口座の9桁 + Luhn の検査数字。

    `account` を渡すと口座の9桁を固定できる。カードテストのグループが、近い番号を作るのに使う。
    """
    account = int(rng.integers(0, 10**9)) if account is None else account
    first_15 = f"{bin6}{account:09d}"
    return first_15 + luhn_check_digit(first_15)


def new_device(rng: np.random.Generator) -> str:
    """A random device fingerprint: 32 hexadecimal characters.

    ランダムな端末の指紋: 16 進数で 32 文字。
    """
    return rng.bytes(16).hex()


def random_subnet(rng: np.random.Generator) -> str:
    """A /24 inside 100.64.0.0/10, the shared address space carriers use behind NAT.

    These are never an individual's public address, which keeps the synthetic data harmless.

    100.64.0.0/10 の中の /24。通信事業者が NAT の内側で使う共用のアドレス帯。

    個人のグローバルアドレスになることがないので、合成データが実害を生まない。
    """
    return f"100.{rng.integers(64, 128)}.{rng.integers(0, 256)}"


def random_ip(rng: np.random.Generator, subnet: str | None = None) -> str:
    """An IP address inside `subnet` ("a.b.c"), or inside a new random subnet when none is given.

    `subnet`（"a.b.c" の形）の中の IP アドレス。指定がなければ、新しいランダムなサブネットから作る。
    """
    return f"{subnet or random_subnet(rng)}.{rng.integers(2, 255)}"


def _digits(rng: np.random.Generator, n: int) -> str:
    """A string of `n` random digits (used for phone numbers, account numbers and IDs).

    ランダムな数字 `n` 桁の文字列（電話番号、口座番号、ID に使う）。
    """
    return "".join(str(d) for d in rng.integers(0, 10, n))


def build_customers(
    rng: np.random.Generator, fake: Faker, n: int, taken: set[str], n_canary: int = 0
) -> pd.DataFrame:
    """One row per customer, with every payment instrument they can pay with.

    `taken` holds the references already in use, so customers built in several calls never clash.
    References are random numbers: an ID must not reveal which group a customer belongs to.

    Out: a frame with one row per customer: reference, name, email, phone, address, home subnet,
    two devices, card (number, expiry, CVV), UPI ID, bank account, wallet ID, and the marks
    `is_canary` and `decoy`.

    顧客1人につき1行。その顧客が支払いに使える手段をすべて持たせる。

    `taken` は使用済みの番号の集合。何回かに分けて顧客を作っても番号が重ならない。
    番号は乱数にする。ID から、顧客がどのグループに属するかが分かってはいけない。

    出力: 顧客1人1行の表。番号、氏名、メール、電話、住所、自宅のサブネット、端末2台、
    カード（番号、有効期限、CVV）、UPI ID、銀行口座、ウォレット ID、目印の `is_canary` と `decoy`。
    """
    refs: list[str] = []
    while len(refs) < n:
        ref = f"CUST-{rng.integers(10_000_000, 100_000_000)}"
        if ref not in taken:
            taken.add(ref)
            refs.append(ref)
    rows = []
    for i in range(n):
        is_canary = i < n_canary
        if is_canary:
            first = CANARY_FIRST[i % len(CANARY_FIRST)]
            last = CANARY_LAST[i // len(CANARY_FIRST) % len(CANARY_LAST)]
            name = f"{first} {last}"
        else:
            name = fake.name()
        slug = "".join(ch for ch in name.lower().replace(" ", ".") if ch.isalpha() or ch == ".").strip(".")
        device_a = new_device(rng)
        rows.append(
            {
                "customer_ref": refs[i],
                "name": name,
                # .example is a reserved TLD, so no mail can reach a real mailbox
                # .example は予約済みの TLD なので、実在のメールボックスには届かない
                "email": f"{slug}{rng.integers(10, 100_000)}@mail.example",
                "phone": f"+91{rng.choice([6, 7, 8, 9])}{_digits(rng, 9)}",
                "address": fake.address().replace("\n", ", "),
                "home_subnet": random_subnet(rng),
                "home_host": int(rng.integers(2, 255)),
                "device_a": device_a,
                "device_b": new_device(rng) if rng.random() < 0.3 else device_a,
                "pan": make_pan(rng, str(rng.choice(BINS))),
                "card_expiry": f"{rng.integers(1, 13):02d}/{rng.integers(27, 31)}",
                "cvv": _digits(rng, 3),
                "upi_id": f"{slug}{rng.integers(10, 1000)}@{rng.choice(UPI_HANDLES)}",
                "bank_account": _digits(rng, 12),
                "ifsc": f"{rng.choice(BANK_CODES)}0{_digits(rng, 6)}",
                "wallet_id": f"WLT{_digits(rng, 10)}",
                "is_canary": is_canary,
                "decoy": "",
            }
        )
    return pd.DataFrame(rows)


def build_merchants(
    rng: np.random.Generator, fake: Faker, n: int, must_include: tuple[str, ...]
) -> pd.DataFrame:
    """Merchant profiles M-20000.. with a sales weight: a few merchants take most of the volume.

    `must_include` lists merchant IDs that have to exist (the ones named in the sample queries).

    加盟店のプロフィール（M-20000〜）。売上の重みつきで、少数の加盟店が取引の大半を占める。

    `must_include` は、必ず存在させる加盟店 ID（質問例に名前が出てくるもの）。
    """
    ids = [f"M-{20000 + i}" for i in range(n)]
    for merchant_id in must_include:
        if merchant_id not in ids:
            replaceable = [i for i, existing in enumerate(ids) if existing not in must_include]
            ids[int(rng.choice(replaceable))] = merchant_id
    weight = 1.0 / np.arange(1, n + 1) ** 0.8
    rng.shuffle(weight)
    merchants = pd.DataFrame(
        {
            "merchant_id": ids,
            "legal_name": [fake.company() for _ in ids],
            "category": rng.choice(MERCHANT_CATEGORIES, n),
            "city": [fake.city() for _ in ids],
            "onboarded_on": [str(d) for d in np.datetime64("2026-11-01") - rng.integers(60, 2200, n)],
            "settlement_account": [_digits(rng, 12) for _ in ids],
            "settlement_ifsc": [f"{rng.choice(BANK_CODES)}0{_digits(rng, 6)}" for _ in ids],
            "weight": weight,
        }
    )
    # The merchants used in the sample queries need enough volume to show a weekly pattern.
    # 質問例に出てくる加盟店は、週ごとの傾向が見えるだけの取引量が必要。
    top = np.sort(weight)[::-1]
    for merchant_id, rank in zip(must_include, (0, 30), strict=False):
        merchants.loc[merchants["merchant_id"] == merchant_id, "weight"] = top[rank]
    merchants["weight"] /= merchants["weight"].sum()
    return merchants


def build_beneficiaries(rng: np.random.Generator, n: int) -> np.ndarray:
    """Accounts that receive transfers: a UPI ID, or a bank account with its IFSC.

    Out: an array of `n` account strings.

    送金を受け取る口座: UPI ID、または銀行口座と IFSC。

    出力: 口座を表す文字列 `n` 個の配列。
    """
    out = []
    for _ in range(n):
        if rng.random() < 0.5:
            out.append(f"acct{_digits(rng, 6)}@{rng.choice(UPI_HANDLES)}")
        else:
            out.append(f"{_digits(rng, 12)}/{rng.choice(BANK_CODES)}0{_digits(rng, 6)}")
    return np.array(out, dtype=object)


def apply_decoys(customers: pd.DataFrame, rng: np.random.Generator, n_nat: int, n_pairs: int) -> None:
    """Legitimate sharing: an office network used by many customers, and family members on one device.

    It changes `customers` in place and marks the rows in the `decoy` column, so that evaluation
    can count how often legitimate sharing is reported as a ring.

    正当な共有: 多くの顧客が使うオフィスのネットワークと、1台の端末を使う家族。

    `customers` をその場で書き換え、`decoy` 列に目印を付ける。評価のときに、正当な共有を
    不正グループと誤って報告した回数を数えられる。
    """
    free = customers.index[~customers["is_canary"]].to_numpy()
    chosen = rng.choice(free, size=n_nat + 2 * n_pairs, replace=False)
    nat, pairs = chosen[:n_nat], chosen[n_nat:].reshape(n_pairs, 2)

    customers.loc[nat, "home_subnet"] = random_subnet(rng)
    customers.loc[nat, "decoy"] = "office_network"
    for first, second in pairs:
        for column in ("device_a", "device_b"):
            customers.loc[second, column] = customers.loc[first, "device_a"]
        customers.loc[[first, second], "decoy"] = "shared_device"
