"""Train the fraud model, set the alert threshold and evaluate both on transactions never trained on.

    make ingest && make worker           # the protected transactions must be in the database
    uv run python -m training.fraud_model

What it does, in order:

  1. reads the stored (tokenised) transactions in time order and builds each one's features with
     the same `FeatureState` the worker uses, so training sees exactly what production sees;
  2. joins the ground-truth labels from the generator's `labels/` folder. The labels are read
     from that file here and nowhere else; they never enter the database;
  3. splits BY TIME: the first 80% of the transactions train the model, the last 20% test it.
     A random split would put transactions of the same fraud ring, and the future, into training;
  4. fits a logistic regression on the training part and writes it as JSON;
  5. sets the alert threshold on the training part only: the score at which an analyst team would
     get the agreed number of alerts a day (assumption A-01: 400 a day);
  6. measures, once, on the test part: precision and recall, by kind of fraud, by rule, at several
     alert budgets, with a gradient-boosting model next to it for comparison.

Scores are computed for the evaluation by the production code (`LinearModel` and the rules), not
by scikit-learn, so the numbers in the report are the numbers the worker produces.

The command ends with a non-zero status when recall at the agreed budget is below the target.

不正モデルを訓練し、アラートのしきい値を決め、訓練に使っていない取引でその両方を評価する。

順番にやること:

  1. 保存されている（トークン化済みの）取引を時刻の順に読み、ワーカーと同じ `FeatureState` で
     特徴量を作る。訓練が見るものは、本番が見るものとまったく同じになる
  2. 生成器の `labels/` フォルダから、正解ラベルを突き合わせる。ラベルを読むのはここだけで、
     データベースには決して入れない
  3. 「時間で」分ける: 最初の 80% の取引でモデルを訓練し、最後の 20% でテストする。
     ランダムに分けると、同じ不正グループの取引や、未来の取引が、訓練に入ってしまう
  4. 訓練の部分でロジスティック回帰を当てはめ、JSON として書く
  5. アラートのしきい値を、訓練の部分だけで決める: アナリストのチームが、合意した件数のアラートを
     1日に受け取ることになるスコア（仮定 A-01: 1 日 400 件）
  6. テストの部分で、1回だけ測る: precision と recall を、不正の種類ごと、ルールごと、
     いくつかのアラートの件数ごとに。比較のために、勾配ブースティングのモデルも並べる

評価のためのスコアは、scikit-learn ではなく、本番のコード（`LinearModel` とルール）で計算する。
だから、レポートの数字は、ワーカーが出す数字そのものになる。

合意した件数での recall が目標を下回ったら、0 以外の終了コードで終わる。
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import psycopg
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.models import TransactionEvent
from riskcopilot.scoring.features import DeclineHistory, FeatureState
from riskcopilot.scoring.history import load_declines, stored_transactions
from riskcopilot.scoring.model import MODEL_FILE, LinearModel
from riskcopilot.scoring.rules import RULES
from riskcopilot.scoring.scorer import RULE_SCORE

# The inputs of the model, in the order they are written to the model file.
#
# The model describes the transaction and the customer's own behaviour. Two groups of features
# that `FeatureState` computes are left out on purpose:
#   - sharing between customers (customers per device, per subnet). In the model they raised the
#     score of legitimate shared use: on a validation split inside the training part, 27% of the
#     transactions from family devices and office networks were alerted, against 8% of other
#     legitimate ones. Without them it was 11%, for 0.6 points of recall. Sharing above a clear
#     threshold is a rule (R_SHARED_DEVICE); sharing as a link between cases is step 5.
#   - bursts (declines, transactions per card range in 30 minutes). The training period holds no
#     card-testing attack, so the model cannot learn from them; the rule R_CARD_TESTING uses them.
# モデルの入力。モデルのファイルに書く順番。
#
# モデルは、取引そのものと、その顧客自身のふるまいを見る。`FeatureState` が計算する特徴量のうち、
# 次の2つのまとまりは、わざと入れていない:
#   - 顧客どうしの共有（端末あたり・サブネットあたりの顧客の数）。モデルに入れると、正当な共有の
#     スコアまで上がった: 訓練の部分の中に作った検証用の区間で、家族の端末やオフィスのネットワークの
#     取引の 27% にアラートが出た（ほかの正当な取引は 8%）。外すと 11% になり、recall の低下は
#     0.6 ポイントだった。はっきりしたしきい値を超える共有はルール（R_SHARED_DEVICE）で扱い、
#     ケースどうしのつながりとしての共有は、ステップ5で扱う
#   - 短時間の集中（30 分の拒否の件数、カードの範囲ごとの取引の件数）。訓練の期間にはカードテストの
#     攻撃がないので、モデルはここから学べない。ルール R_CARD_TESTING が使う
FEATURES = [
    "log_amount",
    "log_amount_ratio",
    "is_transfer",
    "is_cash_out",
    "is_payment",
    "is_refund",
    "customer_prior_txns",
    "first_txn",
    "new_device",
    "new_subnet",
    "new_beneficiary",
    "same_amount_10m",
    "log_beneficiary_senders_7d",
    "out_new_beneficiary_amount",
    "new_device_amount",
    "new_subnet_amount",
]
TRAIN_SHARE = 0.8
# Assumption A-01: the number of alerts a day the analyst team can review. Agreed 2026-12-13.
# 仮定 A-01: アナリストのチームが1日に見られるアラートの件数。2026-12-13 に合意。
AGREED_ALERTS_PER_DAY = 400
BUDGETS = (200, 300, 400, 500)
RECALL_TARGET = 0.80
HIGH_THRESHOLD = 0.90
DAY = 86_400.0


@dataclass
class Dataset:
    """The transactions in time order with their features, rule hits and ground truth.

    `origin` is "legit", "paysim" (a fraud of the base dataset) or the ID of a planted ring.

    時刻の順に並んだ取引と、その特徴量、ルールの発火、正解。

    `origin` は "legit"、"paysim"（土台のデータセットの不正）、または仕込んだ不正グループの ID。
    """

    txn_ids: list[str]
    times: np.ndarray
    features: list[dict[str, float]]
    matrix: np.ndarray
    rule_hits: dict[str, np.ndarray]
    fraud: np.ndarray
    origin: np.ndarray
    decoy: np.ndarray

    @property
    def any_rule(self) -> np.ndarray:
        """Whether at least one rule fired, per transaction.

        取引ごとに、ルールが1つでも発火したかどうか。
        """
        return np.any(np.column_stack(list(self.rule_hits.values())), axis=1)


def read_labels(path: Path) -> dict[str, dict]:
    """The ground-truth labels by transaction ID. Evaluation and training only.

    取引 ID ごとの正解ラベル。評価と訓練でだけ使う。
    """
    with open(path, encoding="utf-8", newline="") as handle:
        return {row["txn_id"]: row for row in csv.DictReader(handle)}


def build_dataset(
    events: Iterable[TransactionEvent], declines: DeclineHistory, labels: dict[str, dict]
) -> Dataset:
    """Pass the events through `FeatureState` in order and attach the labels.

    In: stored transaction events in time order, the decline history and the labels.
    Out: a `Dataset`. Each event's features are computed before the event is added to the history.

    イベントを順番に `FeatureState` に通し、ラベルを付ける。

    入力: 時刻の順に並んだ保存済みの取引のイベント、拒否の履歴、ラベル。
    出力: `Dataset`。各イベントの特徴量は、そのイベントを履歴に足す前に計算する。
    """
    state = FeatureState(declines)
    ids, times, rows, fraud, origin, decoy = [], [], [], [], [], []
    for event in events:
        rows.append(state.features(event))
        state.observe(event)
        label = labels[event.txn_id]
        ids.append(event.txn_id)
        times.append(event.occurred_at.timestamp())
        fraud.append(label["gt_fraud"] == "1")
        origin.append(label["gt_ring_id"] or ("paysim" if label["gt_fraud"] == "1" else "legit"))
        decoy.append(label.get("decoy", ""))
    return Dataset(
        ids,
        np.array(times),
        rows,
        np.array([[row[name] for name in FEATURES] for row in rows]),
        {rule.code: np.array([rule.applies(row) for row in rows]) for rule in RULES},
        np.array(fraud),
        np.array(origin),
        np.array(decoy),
    )


def fit_model(data: Dataset, train: np.ndarray, review_threshold: float = 0.5) -> LinearModel:
    """Fit a logistic regression on the training rows and return it as the production model object.

    The thresholds of the returned model are provisional until `threshold_for` has been applied.

    訓練の行でロジスティック回帰を当てはめ、本番で使うモデルのオブジェクトとして返す。

    返すモデルのしきい値は、`threshold_for` を当てるまでは仮のもの。
    """
    scaler = StandardScaler().fit(data.matrix[train])
    regression = LogisticRegression(max_iter=5000).fit(
        scaler.transform(data.matrix[train]), data.fraud[train]
    )
    weights = tuple(round(float(w), 6) for w in regression.coef_[0])
    means = tuple(round(float(m), 6) for m in scaler.mean_)
    # A feature that never varies in training has no scale; 1 keeps its contribution at zero.
    # 訓練の中で一度も変化しない特徴量には、ばらつきがない。1 にしておけば、寄与はゼロのまま。
    scales = tuple(round(float(s), 6) if s > 0 else 1.0 for s in scaler.scale_)
    intercept = round(float(regression.intercept_[0]), 6)
    digest = hashlib.sha256(json.dumps([weights, means, scales, intercept]).encode()).hexdigest()[:8]
    through = datetime.fromtimestamp(float(data.times[train].max())).strftime("%Y%m%d")
    return LinearModel(
        f"lr-{through}-{digest}",
        tuple(FEATURES),
        means,
        scales,
        weights,
        intercept,
        review_threshold,
        max(HIGH_THRESHOLD, review_threshold),
    )


def production_scores(model: LinearModel, data: Dataset) -> tuple[np.ndarray, np.ndarray]:
    """The scores the worker would give: (model probability, final score with the rules applied).

    ワーカーが出すはずのスコア:（モデルの確率、ルールを当てたあとの最終スコア）。
    """
    probability = np.array([model.explain(row)[0] for row in data.features])
    return probability, np.where(data.any_rule, np.maximum(probability, RULE_SCORE), probability)


def days_of(times: np.ndarray) -> float:
    """The length of a period in days, from its first to its last transaction.

    期間の長さ（日）。最初の取引から最後の取引まで。
    """
    return float(times.max() - times.min()) / DAY


def threshold_for(scores: np.ndarray, times: np.ndarray, alerts_per_day: float) -> float:
    """The score at or above which the period would have had `alerts_per_day` alerts on average.

    その期間で、平均して1日 `alerts_per_day` 件のアラートになる、スコアの下限。
    """
    count = min(len(scores), max(1, round(alerts_per_day * days_of(times))))
    return float(np.sort(scores)[::-1][count - 1])


def measure(alert: np.ndarray, data: Dataset, part: np.ndarray) -> dict:
    """Precision and recall of the alerts within one part of the data.

    Recall: of the transactions that really were fraud, the share that got an alert.
    Precision: of the alerts, the share that really were fraud.

    データの一部分の中での、アラートの precision と recall。

    recall: 本当に不正だった取引のうち、アラートが出たものの割合。
    precision: アラートのうち、本当に不正だったものの割合。
    """
    alerts, fraud = alert[part], data.fraud[part]
    caught = int((alerts & fraud).sum())
    return {
        "alerts": int(alerts.sum()),
        "alerts_per_day": round(float(alerts.sum()) / days_of(data.times[part]), 1),
        "fraud": int(fraud.sum()),
        "fraud_caught": caught,
        "recall": round(caught / max(1, int(fraud.sum())), 4),
        "precision": round(caught / max(1, int(alerts.sum())), 4),
    }


def by_origin(alert: np.ndarray, data: Dataset, part: np.ndarray) -> dict:
    """For each kind of fraud in the part: how many there were and how many got an alert.

    その部分にある不正の種類ごとに、何件あり、何件にアラートが出たか。
    """
    result = {}
    for origin in sorted(set(data.origin[part]) - {"legit"}):
        rows = part & (data.origin == origin)
        result[origin] = {
            "fraud": int(rows.sum()),
            "alerted": int(alert[rows].sum()),
            "recall": round(float(alert[rows].mean()), 4),
        }
    return result


def same_number_of_alerts(scores: np.ndarray, part: np.ndarray, count: int) -> np.ndarray:
    """The `count` highest-scored transactions of the part, as an alert mask over all rows.

    Used to compare two ways of scoring fairly: both get the same number of alerts.

    その部分の中でスコアの高い順に `count` 件を、全行に対するアラートの目印として返す。

    2つの採点のしかたを公平に比べるために使う: どちらも同じ件数のアラートを出す。
    """
    mask = np.zeros(len(scores), dtype=bool)
    rows = np.flatnonzero(part)
    mask[rows[np.argsort(-scores[rows], kind="stable")[:count]]] = True
    return mask


def evaluate(model: LinearModel, data: Dataset, train: np.ndarray, test: np.ndarray) -> dict:
    """Everything the evaluation report holds. The test part is only measured, never used to choose.

    評価のレポートに入れるものすべて。テストの部分は測るだけで、何かを選ぶのには決して使わない。
    """
    probability, final = production_scores(model, data)
    alert = final >= model.review_threshold
    deployed = measure(alert, data, test)
    budgets = {}
    for budget in BUDGETS:
        at_budget = final >= threshold_for(final[train], data.times[train], budget)
        budgets[str(budget)] = measure(at_budget, data, test)
    count = deployed["alerts"]
    boosted = HistGradientBoostingClassifier(max_iter=200, random_state=0).fit(
        data.matrix[train], data.fraud[train]
    )
    boosted_score = boosted.predict_proba(data.matrix)[:, 1]
    boosted_final = np.where(data.any_rule, np.maximum(boosted_score, RULE_SCORE), boosted_score)
    per_day = Counter(np.floor(data.times[test][alert[test]] / DAY).astype(int))
    rules = {}
    for code, hits in data.rule_hits.items():
        for name, part in (("train", train), ("test", test)):
            fired = int(hits[part].sum())
            right = int((hits & data.fraud)[part].sum())
            rules.setdefault(code, {})[name] = {
                "fired": fired,
                "fraud": right,
                "precision": round(right / fired, 4) if fired else None,
            }
    decoys = test & (data.decoy != "") & ~data.fraud
    return {
        "split": {
            "method": "by time: the first 80% of the transactions train, the last 20% test",
            "train": {"transactions": int(train.sum()), "fraud": int(data.fraud[train].sum())},
            "test": {"transactions": int(test.sum()), "fraud": int(data.fraud[test].sum())},
            "train_until": datetime.fromtimestamp(float(data.times[train].max())).astimezone().isoformat(),
        },
        "model_version": model.version,
        "agreed_alerts_per_day": AGREED_ALERTS_PER_DAY,
        "thresholds": {"review": model.review_threshold, "high": model.high_threshold},
        "threshold_set_on": "training part only",
        "train_at_threshold": measure(alert, data, train),
        "test_at_threshold": deployed,
        "recall_target": RECALL_TARGET,
        "recall_target_met": deployed["recall"] >= RECALL_TARGET,
        "alerts_per_fraud": round(deployed["alerts"] / max(1, deployed["fraud"]), 2),
        "test_by_origin": by_origin(alert, data, test),
        "all_period_by_origin_includes_training_data": by_origin(alert, data, train | test),
        "test_by_budget_threshold_from_training": budgets,
        "test_alerts_per_calendar_day": {
            "mean": round(float(np.mean(list(per_day.values()))), 1),
            "max": max(per_day.values()),
        },
        "test_legitimate_shared_use_alerted": {
            "of": int(decoys.sum()),
            "alerted": int(alert[decoys].sum()),
        },
        "rules": rules,
        "comparison_at_the_same_number_of_test_alerts": {
            "rules_and_logistic_regression": measure(same_number_of_alerts(final, test, count), data, test),
            "logistic_regression_only": measure(same_number_of_alerts(probability, test, count), data, test),
            "rules_only_all_that_fired": measure(data.any_rule, data, test),
            "rules_and_gradient_boosting": measure(
                same_number_of_alerts(boosted_final, test, count), data, test
            ),
        },
    }


def train_and_evaluate(
    events: Iterable[TransactionEvent], declines: DeclineHistory, labels: dict[str, dict]
) -> tuple[dict, dict]:
    """Train, set the threshold and evaluate. Out: (the model file as a dict, the evaluation report).

    訓練し、しきい値を決め、評価する。出力:（モデルのファイルの中身、評価のレポート）。
    """
    data = build_dataset(events, declines, labels)
    cut = int(len(data.txn_ids) * TRAIN_SHARE)
    train = np.arange(len(data.txn_ids)) < cut
    test = ~train
    provisional = fit_model(data, train)
    _, final = production_scores(provisional, data)
    # Two decimals, so that the policy document can state the same number the code uses.
    # 小数第2位まで。ポリシーの文書に、コードが使うのと同じ数字を書けるようにするため。
    review = max(0.01, round(threshold_for(final[train], data.times[train], AGREED_ALERTS_PER_DAY), 2))
    model = fit_model(data, train, review_threshold=review)
    report = evaluate(model, data, train, test)
    weights = sorted(zip(model.features, model.weights, strict=True), key=lambda item: -abs(item[1]))
    file = {
        "version": model.version,
        "note": "Logistic regression on standardised features. Written by training/fraud_model.py.",
        "trained_on": report["split"]["train"] | {"until": report["split"]["train_until"]},
        "features": list(model.features),
        "means": list(model.means),
        "scales": list(model.scales),
        "weights": list(model.weights),
        "intercept": model.intercept,
        "thresholds": {"review": model.review_threshold, "high": model.high_threshold},
        "threshold_basis": f"{AGREED_ALERTS_PER_DAY} alerts a day on the training part (assumption A-01)",
        "strongest_weights": [f"{name}: {weight:+.3f}" for name, weight in weights[:8]],
    }
    return file, report


def main() -> int:
    """Command-line entry point: train on the stored transactions, write the files, print a summary.

    Returns 1 when recall at the agreed budget is below the target, else 0.

    コマンドラインの入口: 保存されている取引で訓練し、ファイルを書き、要約を表示する。

    合意した件数での recall が目標を下回ったら 1、そうでなければ 0 を返す。
    """
    parser = argparse.ArgumentParser(description="Train and evaluate the fraud model.")
    parser.add_argument("--labels", type=Path, default=Path("data/generated/labels/transactions_labels.csv"))
    parser.add_argument("--model-out", type=Path, default=MODEL_FILE)
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/scoring-evaluation.json"))
    args = parser.parse_args()
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        declines = load_declines(connection)
        events = list(stored_transactions(connection))
    file, report = train_and_evaluate(events, declines, read_labels(args.labels))
    args.model_out.write_text(json.dumps(file, indent=2) + "\n", encoding="utf-8")
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    test = report["test_at_threshold"]
    print(f"model {file['version']}  review threshold {file['thresholds']['review']}")
    print(f"split: train {report['split']['train']}  test {report['split']['test']}")
    print(
        f"test at the threshold: {test['alerts']} alerts ({test['alerts_per_day']}/day), "
        f"recall {test['recall']} ({test['fraud_caught']}/{test['fraud']}), precision {test['precision']}"
    )
    print("by origin (test):", json.dumps(report["test_by_origin"]))
    whole = report["all_period_by_origin_includes_training_data"]
    print("by origin (all period, includes training data):", json.dumps(whole))
    for budget, result in report["test_by_budget_threshold_from_training"].items():
        print(
            f"  threshold for {budget}/day on training -> test: {result['alerts_per_day']}/day, "
            f"recall {result['recall']}, precision {result['precision']}"
        )
    for name, result in report["comparison_at_the_same_number_of_test_alerts"].items():
        print(
            f"  {name}: alerts {result['alerts']}, recall {result['recall']}, precision {result['precision']}"
        )
    print("rules:", json.dumps(report["rules"]))
    print("legitimate shared use alerted (test):", report["test_legitimate_shared_use_alerted"])
    print("strongest weights:", file["strongest_weights"])
    if not report["recall_target_met"]:
        print(f"FAIL: recall {test['recall']} is below the target {RECALL_TARGET}")
        return 1
    print(f"PASS: recall {test['recall']} >= {RECALL_TARGET} at the agreed budget")
    return 0


if __name__ == "__main__":
    sys.exit(main())
