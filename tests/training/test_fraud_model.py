"""Training and evaluation of the fraud model, on the small dataset and a real PostgreSQL.

小さいデータセットと本物の PostgreSQL を使って、不正モデルの訓練と評価を確かめる。
"""

import json

import numpy as np
import psycopg
import pytest

from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.features import FeatureState
from riskcopilot.scoring.history import load_declines, stored_transactions
from riskcopilot.scoring.model import MODEL_FILE, LinearModel
from riskcopilot.scoring.scorer import FEATURE_CODES
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run
from training.fraud_model import (
    AGREED_ALERTS_PER_DAY,
    FEATURES,
    RECALL_TARGET,
    build_dataset,
    measure,
    read_labels,
    same_number_of_alerts,
    threshold_for,
    train_and_evaluate,
)

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}


@pytest.fixture
def stored(connection, database, out):
    """The small dataset's transactions stored through the stream. Out: (events, declines, labels).

    小さいデータセットの取引を、ストリーム経由で保存する。出力:（イベント、拒否の履歴、ラベル）。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in SOURCES:
        if source.name in NEEDED:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
    with psycopg.connect(database["app"]) as app:
        run(broker.consumer(TRANSACTIONS_TOPIC, GROUP), broker.producer(), app, until_idle=0, poll_seconds=0)
    events = list(stored_transactions(connection))
    return events, load_declines(connection), read_labels(out / "labels" / "transactions_labels.csv")


def test_dataset_is_in_time_order_and_labels_never_reach_the_database(stored, connection):
    """Training rows follow time, every row has a label from the file, and no table has a label column.

    訓練の行は時刻の順に並び、どの行にもファイルから読んだラベルがある。ラベルの列を持つ表はない。
    """
    events, declines, labels = stored
    data = build_dataset(events, declines, labels)
    columns = [
        row[0]
        for row in connection.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema IN ('public', 'vault')"
        )
    ]

    assert len(data.txn_ids) == len(events) > 1000
    assert np.all(np.diff(data.times) >= 0)
    assert data.matrix.shape == (len(events), len(FEATURES))
    assert 0 < data.fraud.sum() < len(events)
    assert {"legit", "paysim", "R2"} <= set(data.origin)
    # `ring_id` on a case is the ring that correlation detected, not the ground truth (`gt_ring_id`).
    # ケースの `ring_id` は、相関が検出したグループ。正解（`gt_ring_id`）ではない。
    assert [name for name in columns if name.startswith("gt_") or "fraud" in name or "decoy" in name] == []


def test_training_writes_a_model_the_worker_can_load(stored, tmp_path):
    """The model file that training produces loads as the production model and names real features.

    訓練が作るモデルのファイルは、本番のモデルとして読み込める。挙げている特徴量は、実在するもの。
    """
    file, report = train_and_evaluate(*stored)
    path = tmp_path / "fraud_model.json"
    path.write_text(json.dumps(file))
    model = LinearModel.load(path)
    known = set(FeatureState().features(stored[0][0]))

    assert model.version.startswith("lr-")
    assert list(model.features) == FEATURES
    assert set(FEATURES) <= known
    assert set(FEATURES) <= set(FEATURE_CODES)
    assert 0 < model.review_threshold <= model.high_threshold <= 1
    assert model.review_threshold == round(model.review_threshold, 2)
    assert report["model_version"] == model.version


def test_split_is_by_time_and_the_threshold_comes_from_the_training_part(stored):
    """The first 80% of the transactions train, the last 20% test; the report says how the threshold was set.

    最初の 80% の取引で訓練し、最後の 20% でテストする。レポートに、しきい値の決め方が書かれている。
    """
    events = stored[0]
    _, report = train_and_evaluate(*stored)
    split = report["split"]

    assert split["train"]["transactions"] == int(len(events) * 0.8)
    assert split["test"]["transactions"] == len(events) - split["train"]["transactions"]
    assert report["threshold_set_on"] == "training part only"
    assert report["agreed_alerts_per_day"] == AGREED_ALERTS_PER_DAY == 400
    assert report["recall_target"] == RECALL_TARGET == 0.8


def test_report_states_recall_as_caught_over_all_fraud_in_the_test_part(stored):
    """Recall is fraud that got an alert over all fraud in the test part; the report carries both numbers.

    recall は、テストの部分の不正のうち、アラートが出たものの割合。レポートには、その両方の数が入る。
    """
    _, report = train_and_evaluate(*stored)
    test = report["test_at_threshold"]
    by_origin = report["test_by_origin"]

    assert test["fraud"] == report["split"]["test"]["fraud"]
    assert test["recall"] == round(test["fraud_caught"] / test["fraud"], 4)
    assert test["precision"] == round(test["fraud_caught"] / test["alerts"], 4)
    assert sum(part["fraud"] for part in by_origin.values()) == test["fraud"]
    assert sum(part["alerted"] for part in by_origin.values()) == test["fraud_caught"]
    assert set(report["test_by_budget_threshold_from_training"]) == {"200", "300", "400", "500"}
    assert set(report["rules"]) == {
        "R_REPEAT_AMOUNT",
        "R_CARD_TESTING",
        "R_MULE_BENEFICIARY",
        "R_SHARED_DEVICE",
    }
    assert "rules_and_gradient_boosting" in report["comparison_at_the_same_number_of_test_alerts"]


def test_card_testing_is_caught_by_its_rule_although_training_never_saw_it(stored):
    """The card-testing ring lies in the last minutes; the rule fires in the test part and never in training.

    カードテストのグループは最後の数分にある。ルールは、テストの部分で発火し、訓練の部分では一度も発火しない。
    """
    _, report = train_and_evaluate(*stored)
    rule = report["rules"]["R_CARD_TESTING"]

    assert rule["train"]["fired"] == 0
    assert rule["test"]["fired"] > 0
    assert rule["test"]["precision"] == 1.0
    assert report["test_by_origin"]["R2"]["recall"] > 0.5


def test_training_is_deterministic(stored):
    """The same transactions give the same model file and the same report.

    同じ取引からは、同じモデルのファイルと、同じレポートができる。
    """
    assert train_and_evaluate(*stored) == train_and_evaluate(*stored)


def test_threshold_and_measures_on_a_hand_made_example(stored):
    """Four scores over two days: the threshold for one alert a day is the second-highest score.

    2日間に4つのスコア: 1日1件のアラートになるしきい値は、2番目に高いスコア。
    """
    scores = np.array([0.9, 0.1, 0.6, 0.3])
    times = np.array([0.0, 40_000.0, 100_000.0, 172_800.0])
    data = build_dataset(stored[0][:4], stored[1], stored[2])
    data.fraud = np.array([True, False, True, True])
    data.times = times
    everything = np.ones(4, dtype=bool)
    alert = scores >= threshold_for(scores, times, 1)

    result = measure(alert, data, everything)

    assert threshold_for(scores, times, 1) == 0.6
    assert (result["alerts"], result["fraud"], result["fraud_caught"]) == (2, 3, 2)
    assert (result["recall"], result["precision"], result["alerts_per_day"]) == (0.6667, 1.0, 1.0)
    assert same_number_of_alerts(scores, everything, 1).tolist() == [True, False, False, False]


def test_committed_model_is_a_trained_one():
    """The model file in the repository was written by training, not by hand.

    リポジトリにあるモデルのファイルは、手で書いたものではなく、訓練が書いたもの。
    """
    file = json.loads(MODEL_FILE.read_text())

    assert file["version"].startswith("lr-")
    assert file["features"] == FEATURES
    assert file["trained_on"]["transactions"] > 10_000
    assert "400 alerts a day" in file["threshold_basis"]
