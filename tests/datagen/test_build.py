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
    folder = tmp_path_factory.mktemp("generated")
    write(generate(CFG, synthetic_base(CFG.n_transactions * 2, CFG.seed)), CFG, folder, "synthetic-base")
    return folder


@pytest.fixture(scope="module")
def batch(out):
    return pd.read_csv(out / "transactions.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def stream(out):
    return [json.loads(line) for line in (out / "transactions_stream.jsonl").read_text().splitlines()]


@pytest.fixture(scope="module")
def labels(out):
    return pd.read_csv(out / "labels" / "transactions_labels.csv", dtype=str, keep_default_na=False)


def test_luhn_check_accepts_a_valid_number_and_rejects_a_changed_digit():
    assert is_luhn_valid("4111111111111111")
    assert not is_luhn_valid("4111111111111112")


def test_total_is_exact_and_split_into_batch_and_stream(batch, stream, labels):
    assert len(batch) + len(stream) == CFG.n_transactions == len(labels)
    assert len(stream) == CFG.n_stream
    assert labels["txn_id"].is_unique


def test_stream_holds_the_latest_transactions(batch, stream):
    assert min(event["occurred_at"] for event in stream) >= batch["timestamp"].max()


def test_same_seed_gives_identical_files(out, tmp_path):
    write(generate(CFG, synthetic_base(CFG.n_transactions * 2, CFG.seed)), CFG, tmp_path, "synthetic-base")

    first = json.loads((out / "manifest.json").read_text())["sha256"]
    second = json.loads((tmp_path / "manifest.json").read_text())["sha256"]
    assert first == second


def test_raw_files_carry_no_ground_truth(batch, stream):
    hidden = set(LABEL_COLUMNS) - {"txn_id"}
    assert hidden.isdisjoint(batch.columns)
    assert not any(key.startswith("gt_") for key in json.dumps(stream[0]).replace('"', " ").split())


def test_raw_card_data_is_in_clear_so_that_ingestion_has_something_to_protect(batch):
    cards = batch[batch["payment_method"] == "card"]

    assert cards["card_number"].map(is_luhn_valid).all()
    assert (cards["card_cvv"].str.len() == 3).all()
    assert (batch.loc[batch["payment_method"] != "card", "card_number"] == "").all()


def test_five_rings_have_the_configured_sizes(labels):
    sizes = labels[labels["gt_ring_id"] != ""]["gt_ring_id"].value_counts().to_dict()

    assert sizes == CFG.ring_sizes
    assert (labels.loc[labels["gt_ring_id"] != "", "gt_fraud"] == "1").all()


def test_card_testing_ring_fits_the_first_sample_query(out):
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
    refunds = batch[batch["txn_kind"] == "refund"]
    original = batch.set_index("txn_id").reindex(refunds["refund_of"])

    # The original may be in the stream file
    # 元の購入がストリーム側のファイルにあることもある
    found = original["customer_ref"].notna().to_numpy()
    assert found.any()
    assert (original["customer_ref"].to_numpy()[found] == refunds["customer_ref"].to_numpy()[found]).all()
    assert (original["timestamp"].to_numpy()[found] < refunds["timestamp"].to_numpy()[found]).all()


def test_spike_merchant_refund_rate_rises_in_the_last_days(out):
    spike = json.loads((out / "labels" / "merchant_scenarios.json").read_text())[CFG.spike_merchant]

    assert spike["last_days"]["purchases"] >= 20
    assert spike["ratio"] >= 2.0


def test_every_canary_customer_is_planted_and_listed(out, batch, stream):
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    planted = canaries[canaries["planted_in"].map(len) > 0]

    assert canaries["customer_ref"].nunique() == CFG.n_canary_customers
    for kind in ("name", "email", "phone", "pan", "upi_id", "device_fingerprint", "ip_address"):
        assert (planted["type"] == kind).sum() == CFG.n_canary_customers, kind
    assert batch["customer_name"].str.startswith(CANARY_FIRST).sum() >= CFG.n_canary_customers
    assert sum(e["customer"]["name"].startswith(CANARY_FIRST) for e in stream) >= CFG.n_canary_customers


def test_stream_event_nests_the_instrument_under_payment(stream):
    card_event = next(e for e in stream if e["payment"]["method"] == "card")

    assert set(card_event["payment"]["card"]) == {"number", "expiry", "cvv"}
    assert set(card_event["device"]) == {"fingerprint", "ip"}
