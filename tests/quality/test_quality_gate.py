"""The quality gate: the numbers a release must reach before it is built (CICD-08, EVAL-01 to EVAL-05).

Two kinds of check:

    measured here   on the small dataset, with the model, rules and thresholds exactly as they
                    would ship: recall and precision of the alerts, the planted rings, the
                    judgement of evidence, and that every claim of a drafted letter is backed
    read from file  the reports of the same measures on the full dataset (docs/evidence) must
                    belong to the model and the prompt of this release and meet the thresholds.
                    A changed model whose full evaluation was not run again does not pass.

The thresholds are in `riskcopilot.release.gates`.

品質ゲート: リリースを作る前に達していなければならない数字（CICD-08、EVAL-01〜05）。

確かめ方は2種類:

    ここで測る          小さいデータセットで、出荷するモデル・ルール・しきい値そのままで:
                        アラートの recall と precision、仕込んだ不正グループ、証拠の判定、
                        そして、下書きの主張がすべて出典に支えられていること
    ファイルから読む    全量のデータセットでの同じ指標のレポート（docs/evidence）が、このリリースの
                        モデルとプロンプトのものであり、しきい値を満たしていること。
                        モデルを変えたのに、全量の評価をやり直していないリリースは、通らない。

しきい値は `riskcopilot.release.gates` にある。
"""

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from datagen.sale_day import sale_day
from riskcopilot.config import Settings
from riskcopilot.copilot import chat
from riskcopilot.disputes.drafting import DRAFTED, INSUFFICIENT, draft_representment
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.models import TransactionEvent
from riskcopilot.release import gates
from riskcopilot.release.manifest import components
from riskcopilot.retrieval.indexer import sync_chunks
from riskcopilot.retrieval.search import Retriever
from riskcopilot.scoring.history import rebuild_state, stored_transactions
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from training.evidence_completeness import evaluate as evidence_report
from training.fraud_model import read_labels
from training.ring_detection import evaluate as ring_report

EVIDENCE = Path(__file__).parents[2] / "docs" / "evidence"


def stored(name: str) -> dict:
    """A report of the full dataset from docs/evidence.

    docs/evidence にある、全量のデータセットのレポート。
    """
    return json.loads((EVIDENCE / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def measured(loaded, out):
    """What the gate measures on the small dataset, computed once. Out: a dict of the measures.

    ゲートが小さいデータセットで測るもの。1回だけ計算する。出力: 指標の辞書。
    """
    labels = read_labels(out / "labels" / "transactions_labels.csv")
    rows = loaded.execute("SELECT txn_id, band FROM scores").fetchall()
    fraud = {txn_id for txn_id, label in labels.items() if label["gt_fraud"] == "1"} & {
        row[0] for row in rows
    }
    alerted = {txn_id for txn_id, band in rows if band != "none"}
    with open(out / "labels" / "dispute_evidence.csv", encoding="utf-8", newline="") as handle:
        evidence_labels = list(csv.DictReader(handle))
    return {
        "transactions": len(rows),
        "fraud": len(fraud),
        "alerts": len(alerted),
        "recall": round(len(alerted & fraud) / len(fraud), 4),
        "precision": round(len(alerted & fraud) / len(alerted), 4),
        "rings": ring_report(loaded, labels),
        "evidence": evidence_report(loaded, evidence_labels),
        "incomplete": {row["dispute_id"] for row in evidence_labels if row["complete"] == "False"},
    }


def test_alerts_catch_enough_of_the_fraud_and_are_not_mostly_noise(measured):
    """Recall and precision of the shipped model and rules on the labelled small dataset.

    出荷するモデルとルールの、ラベルつきの小さいデータセットでの recall と precision。
    """
    assert measured["fraud"] > 100 and measured["transactions"] > 1000
    assert measured["recall"] >= gates.RECALL_MIN, measured
    assert measured["precision"] >= gates.PRECISION_MIN, measured


def test_good_customers_buying_twice_on_a_sale_day_are_not_alerted(loaded, out):
    """The shipped model and rules, with the dataset as history, on a sale day made of good purchases only.

    400 good customers buy the same-priced item twice within the hour. None of it is fraud, so
    every alert here is a false one. Found in the bad-release drill (docs/postmortems): a rule
    widened to an hour kept recall and precision above their limits and alerted on half of these.

    出荷するモデルとルールを、データセットを履歴として、正常な購入だけでできたセール日に当てる。

    正常な顧客 400 人が、同じ値段の商品を1時間のうちに2回買う。どれも不正ではないので、ここで出るアラートは
    すべて誤検知である。悪いリリースの訓練で見つけた（docs/postmortems）: 1時間に広げたルールは、recall と
    precision を下限より上に保ったまま、この購入の半分をアラートにした。
    """
    labels = read_labels(out / "labels" / "transactions_labels.csv")
    fraud = {txn_id for txn_id, label in labels.items() if label["gt_fraud"] == "1"}
    history = [event.model_dump(mode="json") for event in stored_transactions(loaded)]
    start = datetime.fromisoformat(max(event["occurred_at"] for event in history)) + timedelta(hours=6)
    state, _ = rebuild_state(loaded)
    loaded.rollback()
    scorer = Scorer(LinearModel.load(), state)
    purchases = [TransactionEvent.model_validate(event) for event in sale_day(history, fraud, start)]
    alerted = 0
    for purchase in purchases:
        alerted += scorer.score(purchase).band != "none"
        scorer.observe(purchase)

    assert len(purchases) == 800
    assert alerted / len(purchases) <= gates.SALE_DAY_ALERTS_MAX, f"{alerted} of {len(purchases)} alerted"


def test_planted_rings_are_found_and_none_is_invented(measured):
    """At least three of the five planted rings are found, and no ring without a planted one behind it.

    仕込んだ 5 つの不正グループのうち 3 つ以上を見つけ、仕込んでいないグループを作り出さない。
    """
    rings = measured["rings"]

    assert rings["planted_rings"] == 5
    assert rings["rings_found"] >= gates.RINGS_FOUND_MIN, rings
    assert rings["false_rings"] <= gates.FALSE_RINGS_MAX, rings


def test_evidence_is_judged_as_labelled(measured):
    """Complete or incomplete, and what is missing, agree with the labels for enough disputes.

    証拠がそろっているかどうかと、足りないものが、十分な割合の異議でラベルと合う。
    """
    evidence = measured["evidence"]

    assert evidence["with_evidence"]["disputes"] > 10
    assert evidence["with_evidence"]["share"] >= gates.EVIDENCE_AGREEMENT_MIN, evidence


def test_every_claim_of_a_drafted_letter_is_backed_and_missing_evidence_is_said(loaded, measured):
    """For every dispute with evidence: each claim of the letter cites sources that hold its facts.

    "Backed" is the verdict of the citation check (`disputes.citations.check`, which has tests of
    its own): the claim names sources, and no record, number or token in it is absent from them.
    A dispute whose required evidence is missing gets no letter but the statement of what is
    missing. The model is the stand-in, so this measures the pipeline around the model; the
    measure with the real model is read from its report in the next test.

    証拠のある異議すべてについて: 反論文の主張は、どれも、その事実を含む出典を挙げている。
    「支えられている」とは、出典の検査（`disputes.citations.check`。専用のテストがある）の判定のこと:
    主張が出典を挙げていて、主張の中の記録・数字・トークンが、どれも出典にある。
    必要な証拠が足りない異議には、反論文を書かず、足りないものを述べる。
    モデルは代役なので、ここで測るのは、モデルの周りの仕組み。本物のモデルでの指標は、次のテストで、
    レポートから読む。
    """
    sync_chunks(loaded)
    gateway, search = LlmGateway(FakeLlm(), "fake"), Retriever(None, None)
    disputes = [
        row[0]
        for row in loaded.execute(
            "SELECT DISTINCT dispute_id FROM documents WHERE kind = 'evidence' ORDER BY dispute_id"
        )
    ]
    claims = backed = letters = refused = 0
    for dispute_id in disputes:
        result = draft_representment(loaded, dispute_id, gateway, search)
        if dispute_id in measured["incomplete"]:
            assert result.status == INSUFFICIENT and not result.letter and result.missing, dispute_id
            refused += 1
            continue
        assert result.status == DRAFTED, (dispute_id, result.status, result.message)
        letters += 1
        for claim in result.claims:
            claims += 1
            backed += bool(claim.sources) and not claim.unsupported
    loaded.rollback()

    assert letters > 5 and refused > 5 and claims > letters
    assert backed / claims >= gates.CITATION_FAITHFULNESS_MIN, (backed, claims)


def test_full_dataset_reports_belong_to_this_release_and_meet_the_thresholds():
    """The evidence in docs/evidence is of this model and this prompt, and reaches the thresholds.

    docs/evidence の証拠が、このモデルとこのプロンプトのものであり、しきい値に達している。
    """
    parts = components(Settings(_env_file=None))
    scoring, rings = stored("scoring-evaluation"), stored("ring-detection")
    evidence, drafts, copilot = (
        stored("evidence-completeness"),
        stored("draft-evaluation"),
        stored("copilot-sample-questions"),
    )

    assert scoring["model_version"] == parts["fraud_model"]["version"], (
        "evaluate the model again (make train)"
    )
    assert scoring["thresholds"] == parts["fraud_model"]["thresholds"]
    assert scoring["test_at_threshold"]["recall"] >= gates.RECALL_MIN
    assert scoring["test_at_threshold"]["precision"] >= gates.PRECISION_MIN
    assert rings["rings_found"] >= gates.RINGS_FOUND_MIN and rings["false_rings"] <= gates.FALSE_RINGS_MAX
    assert evidence["with_evidence"]["share"] >= gates.EVIDENCE_AGREEMENT_MIN
    assert drafts["passed"] and drafts["model"] == parts["llm_model"]
    assert copilot["passed"] and copilot["checks_passed"] == copilot["checks_total"]
    assert copilot["prompt_version"] == chat.PROMPT_VERSION == parts["prompts"]["copilot"]["version"]
    assert copilot["model"] == parts["llm_model"]
