"""The dataset generator, run with the small configuration on a PaySim-shaped stand-in.

データセットの生成器を、小さい設定と PaySim の代用データで動かして確かめる。
"""

import json

import pandas as pd
import pytest

from datagen.build import LABEL_COLUMNS, generate, write
from datagen.config import GenConfig
from datagen.entities import CANARY_FIRST, is_luhn_valid
from datagen.paysim import synthetic_base

CFG = GenConfig.small()


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    """Generate the small dataset once per test module and return its folder.

    小さいデータセットをテストモジュールにつき1回だけ生成し、そのフォルダを返す。
    """
    folder = tmp_path_factory.mktemp("generated")
    write(generate(CFG, synthetic_base(CFG.n_transactions * 2, CFG.seed)), CFG, folder, "synthetic-base")
    return folder


@pytest.fixture(scope="module")
def batch(out):
    """The batch CSV as a frame of strings (empty cells stay empty strings).

    バッチの CSV を、文字列の表として読む（空のセルは空文字のまま）。
    """
    return pd.read_csv(out / "transactions.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def stream(out):
    """The stream file as a list of JSON events.

    ストリームのファイルを、JSON イベントのリストとして読む。
    """
    return [json.loads(line) for line in (out / "transactions_stream.jsonl").read_text().splitlines()]


@pytest.fixture(scope="module")
def labels(out):
    """The ground-truth labels as a frame of strings.

    正解ラベルを、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "transactions_labels.csv", dtype=str, keep_default_na=False)


def test_luhn_check_accepts_a_valid_number_and_rejects_a_changed_digit():
    """The Luhn check itself works: a known valid number passes, one changed digit fails.

    Luhn 検査そのものが正しい: 既知の正しい番号は通り、1桁変えると落ちる。
    """
    assert is_luhn_valid("4111111111111111")
    assert not is_luhn_valid("4111111111111112")


def test_total_is_exact_and_split_into_batch_and_stream(batch, stream, labels):
    """Batch + stream = exactly the configured total, the stream has the configured size, IDs are unique.

    バッチ + ストリーム = 設定した合計とちょうど一致し、ストリームは設定した件数で、ID は重複しない。
    """
    assert len(batch) + len(stream) == CFG.n_transactions == len(labels)
    assert len(stream) == CFG.n_stream
    assert labels["txn_id"].is_unique


def test_stream_holds_the_latest_transactions(batch, stream):
    """Every stream event is at the same time as, or later than, the last batch transaction.

    ストリームのイベントはすべて、バッチの最後の取引と同時か、それより後。
    """
    assert min(event["occurred_at"] for event in stream) >= batch["timestamp"].max()


def test_same_seed_gives_identical_files(out, tmp_path):
    """Reproducibility: a second run with the same seed writes files with the same SHA-256 hashes.

    再現性: 同じ seed でもう一度実行すると、同じ SHA-256 ハッシュのファイルができる。
    """
    write(generate(CFG, synthetic_base(CFG.n_transactions * 2, CFG.seed)), CFG, tmp_path, "synthetic-base")

    first = json.loads((out / "manifest.json").read_text())["sha256"]
    second = json.loads((tmp_path / "manifest.json").read_text())["sha256"]
    assert first == second


def test_raw_files_carry_no_ground_truth(batch, stream):
    """The raw files must not contain the answers: no label column and no `gt_` field.

    生のファイルに答えが入っていてはいけない: ラベルの列も、`gt_` で始まる項目もない。
    """
    hidden = set(LABEL_COLUMNS) - {"txn_id"}
    assert hidden.isdisjoint(batch.columns)
    assert not any(key.startswith("gt_") for key in json.dumps(stream[0]).replace('"', " ").split())


def test_raw_card_data_is_in_clear_so_that_ingestion_has_something_to_protect(batch):
    """Card rows carry a Luhn-valid number and a 3-digit CVV in clear.
    Rows paid by another method carry no card number.

    カードの行には、Luhn 検査を通る番号と3桁の CVV が平文で入っている。
    ほかの決済手段の行には、カード番号がない。
    """
    cards = batch[batch["payment_method"] == "card"]

    assert cards["card_number"].map(is_luhn_valid).all()
    assert (cards["card_cvv"].str.len() == 3).all()
    assert (batch.loc[batch["payment_method"] != "card", "card_number"] == "").all()


def test_five_rings_have_the_configured_sizes(labels):
    """The labels contain exactly the five rings with the configured sizes, all marked as fraud.

    ラベルには設定どおりの件数の不正グループがちょうど5つあり、すべて不正の印が付いている。
    """
    sizes = labels[labels["gt_ring_id"] != ""]["gt_ring_id"].value_counts().to_dict()

    assert sizes == CFG.ring_sizes
    assert (labels.loc[labels["gt_ring_id"] != "", "gt_fraud"] == "1").all()


def test_card_testing_ring_fits_the_first_sample_query(out):
    """R2 matches sample query 1: 18 merchants, all within 30 minutes, just before `demo_now`.

    R2 が質問例1に合う: 加盟店 18、すべて 30 分以内、`demo_now` の直前。
    """
    r2 = next(r for r in json.loads((out / "labels" / "rings.json").read_text()) if r["ring_id"] == "R2")
    first, last = pd.Timestamp(r2["first_timestamp"]), pd.Timestamp(r2["last_timestamp"])

    assert r2["merchants"] == 18
    assert last - first <= pd.Timedelta(minutes=30)
    assert pd.Timestamp(CFG.demo_now) - first <= pd.Timedelta(minutes=30)


def test_transaction_ids_do_not_give_a_ring_away(labels):
    """Ring rows are interleaved with ordinary rows, so their IDs are not one block.

    グループの行は通常の行の間に混ざるので、ID がひとかたまりにならない。
    """
    number = labels["txn_id"].str[2:].astype(int)
    for ring_id in ("R1", "R3", "R4", "R5"):
        members = number[labels["gt_ring_id"] == ring_id]
        assert members.max() - members.min() + 1 > len(members)


def test_refund_points_to_an_earlier_purchase_of_the_same_customer(batch):
    """A refund's `refund_of` is an earlier purchase by the same customer.

    返金の `refund_of` は、同じ顧客による、それより前の購入を指す。
    """
    refunds = batch[batch["txn_kind"] == "refund"]
    original = batch.set_index("txn_id").reindex(refunds["refund_of"])

    # The original may be in the stream file
    # 元の購入がストリーム側のファイルにあることもある
    found = original["customer_ref"].notna().to_numpy()
    assert found.any()
    assert (original["customer_ref"].to_numpy()[found] == refunds["customer_ref"].to_numpy()[found]).all()
    assert (original["timestamp"].to_numpy()[found] < refunds["timestamp"].to_numpy()[found]).all()


def test_spike_merchant_refund_rate_rises_in_the_last_days(out):
    """The spike merchant's refund rate in the last days is at least twice its earlier rate.

    急増させる加盟店の返金率は、最後の数日で、それ以前の2倍以上になる。
    """
    spike = json.loads((out / "labels" / "merchant_scenarios.json").read_text())[CFG.spike_merchant]

    assert spike["last_days"]["purchases"] >= 20
    assert spike["ratio"] >= 2.0


def test_every_canary_customer_is_planted_and_listed(out, batch, stream):
    """Every canary customer appears in both raw files, and canaries.json records where each value is.

    機密値を仕込んだ顧客は全員、生のファイル両方に現れる。canaries.json は各値の場所を記録している。
    """
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    planted = canaries[canaries["planted_in"].map(len) > 0]

    assert canaries["customer_ref"].nunique() == CFG.n_canary_customers
    for kind in ("name", "email", "phone", "pan", "upi_id", "device_fingerprint", "ip_address"):
        assert (planted["type"] == kind).sum() == CFG.n_canary_customers, kind
    assert batch["customer_name"].str.startswith(CANARY_FIRST).sum() >= CFG.n_canary_customers
    assert sum(e["customer"]["name"].startswith(CANARY_FIRST) for e in stream) >= CFG.n_canary_customers


def test_stream_event_nests_the_instrument_under_payment(stream):
    """The stream JSON has its own shape: the card sits under `payment`, device and IP under `device`.

    ストリームの JSON は独自の形: カードは `payment` の下、端末と IP は `device` の下に入る。
    """
    card_event = next(e for e in stream if e["payment"]["method"] == "card")

    assert set(card_event["payment"]["card"]) == {"number", "expiry", "cvv"}
    assert set(card_event["device"]) == {"fingerprint", "ip"}
