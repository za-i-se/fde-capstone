"""Dispute deadlines, the work queue and evidence assembly, on the small dataset and a real PostgreSQL.

小さいデータセットと本物の PostgreSQL を使って、異議の期限、作業キュー、証拠集めを確かめる。
"""

import csv
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pandas as pd
import psycopg
import pytest

from datagen.policies import POLICY_VALUES
from riskcopilot.config import Settings
from riskcopilot.correlation.store import correlate
from riskcopilot.disputes.deadlines import ESCALATION_HOURS, at_risk, bucket_of, now_for, work_queue
from riskcopilot.disputes.evidence import EvidenceDocument, assemble
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run
from training.evidence_completeness import evaluate

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NOW = datetime(2026, 12, 2, tzinfo=UTC)
TABLES = (
    "ring_transactions, ring_members, ring_links, rings, alerts, scores, cases, security_events, "
    "rejected_records, ingestion_runs, token_masks, documents, log_events, disputes, transactions, "
    "reason_codes, merchants, vault.entries"
)


@pytest.fixture(scope="module")
def loaded(database, out):
    """The small dataset ingested once for this module: everything except the name model. Read-only tests.

    このモジュールのために、小さいデータセットを1回だけ取り込む（氏名のモデルは使わない）。
    テストは読むだけ。
    """
    with psycopg.connect(database["owner"]) as connection:
        connection.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        connection.commit()
        broker = InMemoryBroker()
        tokenizer = Tokenizer(TOKEN_KEY)
        for source in SOURCES:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
        connection.commit()
        # The worker stores and scores the transactions that ingestion published.
        # 取り込みが出した取引を、ワーカーが保存して採点する。
        with psycopg.connect(database["app"]) as app:
            state, _ = rebuild_state(app)
            app.rollback()
            run(
                broker.consumer(TRANSACTIONS_TOPIC, GROUP),
                broker.producer(),
                app,
                until_idle=0,
                poll_seconds=0,
                scorer=Scorer(LinearModel.load(), state),
                after_alerts=correlate,
            )
        yield connection


def test_bucket_follows_the_deadline_and_the_escalation_window():
    """Past deadlines are overdue, those within 48 hours are due soon, the rest is later.

    過ぎた期限は overdue、48 時間以内は due_soon、それ以外は later。
    """
    assert bucket_of(NOW - timedelta(minutes=1), NOW) == "overdue"
    assert bucket_of(NOW, NOW) == "due_soon"
    assert bucket_of(NOW + timedelta(hours=48), NOW) == "due_soon"
    assert bucket_of(NOW + timedelta(hours=48, minutes=1), NOW) == "later"


def test_escalation_window_is_the_one_the_policy_states():
    """The 48 hours in the code are the 48 hours printed in policy POL-002.

    コードの 48 時間は、ポリシー POL-002 に印刷されている 48 時間と同じ。
    """
    assert ESCALATION_HOURS == POLICY_VALUES["dispute_escalation_hours"]


def test_now_comes_from_the_settings_when_set():
    """APP_NOW fixes the moment deadlines are measured against; without it the real time is used.

    APP_NOW は、期限を測る基準の時点を固定する。なければ、本当の時刻を使う。
    """
    fixed = Settings(_env_file=None, app_now="2026-12-02T00:00:00Z")
    real = Settings(_env_file=None, app_now=None)

    assert now_for(fixed) == NOW
    assert abs((now_for(real) - datetime.now(UTC)).total_seconds()) < 5


def test_queue_holds_every_open_dispute_in_the_bucket_the_labels_give(loaded, out):
    """Each open dispute is in the queue once, and its bucket equals the generator's label.

    開いている異議はどれも、キューにちょうど1回入っていて、区分は生成器のラベルと同じ。
    """
    labels = pd.read_csv(out / "labels" / "disputes_labels.csv", dtype=str).set_index("dispute_id")
    names = {"overdue": "overdue", "due_soon": "within_48h", "later": "later"}

    queue = work_queue(loaded, NOW)

    open_in_labels = labels[labels["due_bucket"] != "closed"]
    assert len(queue) == len({item.dispute_id for item in queue}) == len(open_in_labels) > 0
    assert all(names[item.bucket] == labels.loc[item.dispute_id, "due_bucket"] for item in queue)
    assert {item.bucket for item in queue} == {"overdue", "due_soon", "later"}
    assert all(item.category == labels.loc[item.dispute_id, "gt_category"] for item in queue)


def test_queue_puts_the_most_urgent_first(loaded):
    """Overdue before due soon before later; within a bucket the nearest deadline comes first.

    期限切れ、期限が近いもの、それ以外の順。同じ区分の中では、期限の近いものが先。
    """
    queue = work_queue(loaded, NOW)
    order = [("overdue", "due_soon", "later").index(item.bucket) for item in queue]

    assert order == sorted(order)
    for bucket in ("overdue", "due_soon", "later"):
        deadlines = [item.due_at for item in queue if item.bucket == bucket]
        assert deadlines == sorted(deadlines)
    assert all(item.hours_left < 0 for item in queue if item.bucket == "overdue")
    assert all(0 <= item.hours_left <= 48 for item in queue if item.bucket == "due_soon")


def test_at_risk_answers_which_disputes_miss_their_deadline_within_48_hours(loaded, out):
    """The at-risk list is exactly the open disputes the labels mark as overdue or due within 48 hours.

    危ない異議の一覧は、ラベルが「期限切れ」か「48 時間以内」としている、開いている異議とちょうど同じ。
    """
    labels = pd.read_csv(out / "labels" / "disputes_labels.csv", dtype=str)
    expected = set(labels.loc[labels["due_bucket"].isin(["overdue", "within_48h"]), "dispute_id"])

    risky = at_risk(loaded, NOW)

    assert {item.dispute_id for item in risky} == expected
    assert expected


def test_queue_says_what_evidence_each_dispute_lacks(loaded):
    """A queue item lists the required documents not on file; with all of them it is complete.

    キューの項目には、必要なのに届いていない文書が並ぶ。全部あれば、そろっている扱いになる。
    """
    queue = work_queue(loaded, NOW)
    complete = [item for item in queue if item.evidence_complete]
    lacking = [item for item in queue if not item.evidence_complete]

    assert complete
    assert lacking
    assert all(set(item.missing_evidence) <= set(item.required_evidence) for item in queue)
    assert all(item.required_evidence for item in queue)


def test_showcase_dispute_has_a_sufficient_pack_with_context(loaded):
    """The showcase dispute: goods not received, all documents on file, transaction and complaint linked.

    見本の異議: 商品の未着、文書はすべて届いていて、取引と苦情がひもづいている。
    """
    pack = assemble(loaded, "CB-77812")

    assert pack.found
    assert pack.category == "goods_not_received"
    assert pack.required == ("order_confirmation", "delivery_proof")
    assert set(pack.on_file) == {"order_confirmation", "delivery_proof", "customer_history", "merchant_notes"}
    assert pack.missing == ()
    assert pack.sufficient
    assert pack.transaction["txn_id"] == pack.txn_id
    assert pack.transaction["amount"] == pack.amount
    assert 0 <= pack.transaction["score"] <= 1
    assert pack.transaction["reason_codes"]
    history = pack.customer_history
    assert 0 <= history["earlier_purchases_at_this_merchant"] <= history["earlier_purchases"]
    assert len(pack.complaints) == 1
    assert pack.merchant_name
    assert all(document.title_matches for document in pack.documents)
    assert all(document.doc_id.startswith("evidence:EV-") for document in pack.documents)


def test_unknown_dispute_is_reported_as_not_found(loaded):
    """An ID that does not exist gives an empty pack that is not sufficient, instead of a guess.

    存在しない ID に対しては、推測せず、「足りない」扱いの空の一式を返す。
    """
    pack = assemble(loaded, "CB-00000")

    assert not pack.found
    assert not pack.sufficient
    assert pack.documents == []


def test_incomplete_packs_are_not_sufficient_and_name_what_is_missing(loaded, out):
    """A dispute whose label says a required document is missing is never called sufficient.

    ラベルが「必要な文書が欠けている」としている異議を、「足りている」と言うことはない。
    """
    with open(out / "labels" / "dispute_evidence.csv", encoding="utf-8", newline="") as handle:
        labels = [row for row in csv.DictReader(handle) if row["available_evidence"]]
    incomplete = [row for row in labels if row["complete"] == "False"]

    assert incomplete
    for row in incomplete:
        pack = assemble(loaded, row["dispute_id"])
        assert not pack.sufficient
        assert set(pack.missing) == set(row["missing_evidence"].split(";"))


def test_evidence_completeness_meets_the_target_on_the_labelled_set(loaded, out):
    """Assembly agrees with the labels for at least 90% of the disputes that have evidence (NFR-20).

    証拠のある異議の 90% 以上で、集めた結果がラベルと一致する（NFR-20）。
    """
    with open(out / "labels" / "dispute_evidence.csv", encoding="utf-8", newline="") as handle:
        labels = list(csv.DictReader(handle))

    report = evaluate(loaded, labels)

    assert report["target_met"]
    assert report["with_evidence"]["share"] >= 0.9
    assert report["with_evidence"]["disputes"] > 10
    assert report["all"]["disputes"] == len(labels)


def test_unreadable_image_does_not_count_as_evidence(loaded):
    """A document that could not be read is on file in name only: it is noted and not counted.

    読めなかった文書は、名前だけ届いている扱い: 注記に残し、数には入れない。
    """
    row = loaded.execute(
        "SELECT dispute_id, doc_id, declared_type FROM documents WHERE kind = 'evidence' "
        "AND dispute_id IN (SELECT dispute_id FROM documents WHERE kind = 'evidence' "
        "GROUP BY 1 HAVING count(*) FILTER (WHERE declared_type = 'order_confirmation') = 1) "
        "AND declared_type = 'order_confirmation' LIMIT 1"
    ).fetchone()
    before = assemble(loaded, row[0])
    loaded.execute("UPDATE documents SET extraction = 'unreadable' WHERE doc_id = %s", (row[1],))

    after = assemble(loaded, row[0])
    loaded.rollback()

    assert "order_confirmation" in before.on_file
    assert "order_confirmation" not in after.on_file
    assert any("could not be read" in note for note in after.notes)


def test_document_whose_title_does_not_fit_its_declared_type_is_noted():
    """The merchant's declaration is cross-checked against the first line of the document.

    加盟店の申告は、文書の1行目と突き合わせる。
    """
    fits = EvidenceDocument("evidence:EV-1", "delivery_proof", "pdf", "pdf", "Proof of delivery\nCourier: X")
    wrong = EvidenceDocument("evidence:EV-2", "delivery_proof", "pdf", "pdf", "Merchant support notes\n...")

    assert fits.title_matches
    assert not wrong.title_matches


def test_pack_holds_no_planted_value(loaded, out):
    """Everything in an evidence pack is protected data: no planted value appears in any of them.

    証拠の一式に入っているのは、保護したデータだけ: 仕込んだ値は、どの一式にも現れない。
    """
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]
    disputes = [
        row[0] for row in loaded.execute("SELECT DISTINCT dispute_id FROM documents WHERE kind = 'evidence'")
    ]
    text = "\n".join(repr(assemble(loaded, dispute_id)) for dispute_id in disputes)

    assert len(disputes) > 5
    assert "EV-" in text
    assert [value for value in canaries if value in text] == []


def test_disputes_code_loads_no_llm_or_language_model():
    """Deadlines and evidence assembly depend on no model: none of that code is loaded.

    期限と証拠集めは、どのモデルにも依存しない: そのコードは、読み込まれてさえいない。
    """
    forbidden = ("litellm", "openai", "anthropic", "presidio_analyzer", "spacy", "sklearn")
    code = (
        "import sys, riskcopilot.disputes.deadlines, riskcopilot.disputes.evidence; "
        f"print(sorted(m for m in sys.modules if m.split('.')[0] in {forbidden!r}))"
    )
    loaded_modules = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded_modules.stdout.strip() == "[]"
