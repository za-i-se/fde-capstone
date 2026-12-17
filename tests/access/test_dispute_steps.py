"""What people do about a dispute whose evidence is missing or whose deadline is near or past (ADR 0044).

An analyst asks the merchant for what is missing; with 48 hours or less left the team lead (an
approver) accepts or contests; after the deadline the team lead records the reason and the loss.
These test who may, when, what is recorded, what the merchant sees, and that the database keeps
the rules also against a code path that goes around the application.

証拠が足りない dispute、期限が近い dispute、期限を過ぎた dispute について、人がすること（ADR 0044）。

アナリストが、足りないものを加盟店に依頼する。期限まで 48 時間以内なら、チームリーダー（承認者）が、
受け入れるか反論するかを決める。期限のあとは、チームリーダーが、理由と損失を記録する。
ここで確かめるのは: 誰ができるか、いつできるか、何が記録されるか、加盟店に何が見えるか。そして、
アプリを迂回するコードに対しても、データベースがルールを守ること。
"""

from datetime import timedelta

import psycopg
import pytest

from riskcopilot.access import dispute_steps, scoped, views
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.dispute_steps import StepRejected
from riskcopilot.disputes.deadlines import ESCALATION_HOURS
from riskcopilot.disputes.drafting import NOT_CONTESTED, draft_representment
from riskcopilot.disputes.evidence import assemble
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.retrieval.search import Retriever
from tests.access.conftest import ANALYST_1, APPROVER_1, APPROVER_2, MERCHANT_A_USER, MERCHANT_B_USER, SUPPORT


@pytest.fixture
def case(db):
    """An open dispute of merchant A that lacks evidence, its deadline and amount; no step left afterwards.

    Out: (the world, the dispute's ID, its deadline, its amount, its currency).

    加盟店 A の、証拠が足りない、open の dispute と、その期限、金額。終わったら、ステップを残さない。
    出力:（舞台、dispute の ID、期限、金額、通貨）。
    """
    open_ones = db.owner.execute(
        "SELECT dispute_id, due_at, amount, currency FROM disputes "
        "WHERE merchant_id = %s AND status = 'open' ORDER BY dispute_id",
        (db.merchant_a,),
    ).fetchall()
    found = next((row for row in open_ones if assemble(db.owner, row[0]).missing), None)
    if found is None:
        dispute_id = db.dispute_a
        db.owner.execute("DELETE FROM documents WHERE dispute_id = %s AND kind = 'evidence'", (dispute_id,))
        db.owner.execute("UPDATE disputes SET status = 'open' WHERE dispute_id = %s", (dispute_id,))
        db.owner.commit()
        found = db.owner.execute(
            "SELECT dispute_id, due_at, amount, currency FROM disputes WHERE dispute_id = %s", (dispute_id,)
        ).fetchone()
    db.owner.rollback()
    yield db, *found
    db.app.rollback()
    db.owner.rollback()
    db.owner.execute("SET session_replication_role = replica")
    db.owner.execute("DELETE FROM dispute_steps")
    db.owner.execute("DELETE FROM drafts WHERE dispute_id = %s", (found[0],))
    db.owner.execute("SET session_replication_role = DEFAULT")
    db.owner.commit()


def refusal(attempt) -> str:
    """Make an attempt that must be refused and return what the person is told.

    断られるはずの試みを行い、本人に伝えられる文を返す。
    """
    with pytest.raises(AccessDenied) as refused:
        attempt()
    return refused.value.reason


def test_an_analyst_asks_the_merchant_for_what_is_missing_and_the_merchant_sees_it(case, audit_of):
    """The request names the missing documents (worked out by the server), is audited, and is shown.

    The merchant user sees when, which documents and the note; not who asked. Staff see the step.

    依頼は、足りない文書（サーバーが求める）を挙げ、監査され、加盟店に届く。
    加盟店のユーザーに見えるのは、いつ、どの文書か、メモ。誰が依頼したかは見えない。スタッフには、ステップが見える。
    """
    db, dispute_id, due_at, _, _ = case
    missing = list(assemble(db.owner, dispute_id).missing)
    now = due_at - timedelta(days=5)

    asked = dispute_steps.request_evidence(
        db.app, db.access, ANALYST_1, dispute_id, "Please send the courier's signed receipt.", now
    )
    db.app.commit()
    for_merchant = views.get_dispute(db.app, db.access, MERCHANT_A_USER, dispute_id)
    for_staff = views.get_dispute(db.app, db.access, ANALYST_1, dispute_id)
    status = db.owner.execute("SELECT status FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()[
        0
    ]
    db.owner.commit()

    assert asked["kinds"] == missing and missing
    assert for_merchant["evidence_requests"] == [
        {"at": now, "kinds": missing, "note": "Please send the courier's signed receipt."}
    ]
    assert "steps" not in for_merchant
    assert [(step["kind"], step["by"]) for step in for_staff["steps"]] == [("evidence_requested", ANALYST_1)]
    assert status == "open"
    recorded = audit_of(ANALYST_1, "dispute_step")[-1]
    assert recorded[1] == "done" and recorded[2] == f"dispute:{dispute_id}"
    assert recorded[3]["kind"] == "evidence_requested" and recorded[3]["kinds"] == missing


def test_a_merchants_list_shows_what_was_asked_of_them_first_and_open_before_finished(case):
    """The dispute evidence was asked for leads the merchant user's list, even with a limit of one.

    Found on staging: a merchant with hundreds of finished disputes got the 50 with the oldest
    deadlines, all finished, and never saw the open one they were asked about. Here a dispute
    of another merchant is lent to this one, finished and with the oldest deadline; it must come last.

    証拠を依頼された dispute が、加盟店ユーザーの一覧の先頭に来る。上限が 1 件でも。
    Staging で見つけた問題: 終わった dispute が何百件もある加盟店には、期限の古い 50 件（すべて終了）だけが
    返り、依頼された open の dispute が見えなかった。ここでは、別の加盟店の dispute を 1 件借りて、終了にし、
    いちばん古い期限にする。それが、最後に来なければならない。
    """
    db, dispute_id, due_at, _, _ = case
    now = due_at - timedelta(days=5)
    finished, was_due, was_status, was_merchant = db.owner.execute(
        "SELECT dispute_id, due_at, status, merchant_id FROM disputes "
        "WHERE merchant_id NOT IN (%s, %s) ORDER BY dispute_id LIMIT 1",
        (db.merchant_a, db.merchant_b),
    ).fetchone()
    db.owner.execute(
        "UPDATE disputes SET status = 'lost', due_at = %s, merchant_id = %s WHERE dispute_id = %s",
        (due_at - timedelta(days=90), db.merchant_a, finished),
    )
    db.owner.commit()

    try:
        before = scoped.list_disputes(db.app, db.access, MERCHANT_A_USER, limit=500)
        dispute_steps.request_evidence(db.app, db.access, ANALYST_1, dispute_id, "", now)
        db.app.commit()
        after = scoped.list_disputes(db.app, db.access, MERCHANT_A_USER, limit=500)
        only_one = scoped.list_disputes(db.app, db.access, MERCHANT_A_USER, limit=1)
        db.app.rollback()
    finally:
        db.owner.rollback()
        db.owner.execute(
            "UPDATE disputes SET status = %s, due_at = %s, merchant_id = %s WHERE dispute_id = %s",
            (was_status, was_due, was_merchant, finished),
        )
        db.owner.commit()

    still_open = [row["status"] == "open" for row in after]
    assert {row["asked_at"] for row in before} == {None}
    assert (after[0]["dispute_id"], after[0]["asked_at"]) == (dispute_id, now)
    assert [row["dispute_id"] for row in only_one] == [dispute_id]
    assert still_open == sorted(still_open, reverse=True) and after[-1]["dispute_id"] == finished
    assert {row["dispute_id"] for row in after} == {row["dispute_id"] for row in before}
    assert {row["merchant_id"] for row in after} == {db.merchant_a}


def test_a_request_for_evidence_is_refused_for_the_wrong_person_time_or_text(case, audit_of):
    """Refused and recorded: other roles, a second request within 24 hours, after the deadline.

    A note that holds a phone number is not stored. Another merchant's user is told what a
    stranger is told. After 25 hours the analyst may ask again.

    断って記録するもの: ほかの役割、24 時間以内の 2 回目の依頼、期限のあと。
    電話番号を含むメモは、保存しない。別の加盟店のユーザーへの答えは、知らない人への答えと同じ。
    25 時間たてば、アナリストは、もう一度依頼できる。
    """
    db, dispute_id, due_at, _, _ = case
    now = due_at - timedelta(days=5)

    def ask(who, at=now, note=""):
        """One request as `who` at `at`. / `who` として、`at` の時点で、依頼を 1 つ出す。"""
        return dispute_steps.request_evidence(db.app, db.access, who, dispute_id, note, at)

    by_support = refusal(lambda: ask(SUPPORT))
    by_approver = refusal(lambda: ask(APPROVER_1))
    by_merchant = refusal(lambda: ask(MERCHANT_A_USER))
    with pytest.raises(StepRejected):
        ask(ANALYST_1, note="Call the customer on +91 98765 43210.")
    with pytest.raises(StepRejected):
        ask(ANALYST_1, note="x" * 301)
    ask(ANALYST_1)
    db.app.commit()
    twice = refusal(lambda: ask(ANALYST_1, now + timedelta(hours=23)))
    ask(ANALYST_1, now + timedelta(hours=25))
    db.app.commit()
    late = refusal(lambda: ask(ANALYST_1, due_at + timedelta(minutes=1)))
    with pytest.raises(AccessDenied):
        views.get_dispute(db.app, db.access, MERCHANT_B_USER, dispute_id)
    with pytest.raises(LookupError):
        dispute_steps.request_evidence(db.app, db.access, ANALYST_1, "CB-NOT-THERE", "", now)
    kept = db.owner.execute(
        "SELECT count(*) FROM dispute_steps WHERE dispute_id = %s", (dispute_id,)
    ).fetchone()[0]
    db.owner.commit()

    assert by_support == by_approver == by_merchant == "The role required for this is missing."
    assert "24 hours" in twice and "deadline has passed" in late
    assert kept == 2
    assert [row[1] for row in audit_of(SUPPORT, "request_evidence")][-1] == "denied"


def test_nothing_is_asked_for_when_nothing_is_missing(db):
    """A dispute whose evidence is complete gets no request.

    証拠がそろっている dispute には、依頼しない。
    """
    complete = next(
        (
            row
            for row in db.owner.execute(
                "SELECT dispute_id, due_at FROM disputes WHERE status = 'open' ORDER BY dispute_id"
            ).fetchall()
            if assemble(db.owner, row[0]).found and not assemble(db.owner, row[0]).missing
        ),
        None,
    )
    db.owner.rollback()
    if complete is None:
        pytest.skip("the small dataset has no open dispute with complete evidence")

    told = refusal(
        lambda: dispute_steps.request_evidence(
            db.app, db.access, ANALYST_1, complete[0], "", complete[1] - timedelta(days=3)
        )
    )

    assert told == "No evidence is missing for this dispute."


def test_the_team_lead_decides_inside_the_escalation_window_and_an_accepted_dispute_gets_no_letter(case):
    """An approver accepts with a reason; a draft then asks no model; contesting later opens the way again.

    承認者が、理由を付けて受け入れる。そのあとの下書きは、モデルに尋ねない。あとで「反論する」と決め直すと、
    また下書きに進める。
    """
    db, dispute_id, due_at, _, _ = case
    gateway = LlmGateway(FakeLlm(), "fake")
    now = due_at - timedelta(hours=ESCALATION_HOURS - 1)

    decided = dispute_steps.decide(
        db.app, db.access, APPROVER_1, dispute_id, "accept", "The merchant has no proof of delivery.", now
    )
    db.app.commit()
    calls_before = db.owner.execute("SELECT count(*) FROM llm_calls").fetchone()[0]
    accepted = draft_representment(db.app, dispute_id, gateway, Retriever(None, None))
    db.app.commit()
    calls_after = db.owner.execute("SELECT count(*) FROM llm_calls").fetchone()[0]
    dispute_steps.decide(
        db.app,
        db.access,
        APPROVER_2,
        dispute_id,
        "contest",
        "The receipt arrived after all.",
        now + timedelta(hours=1),
    )
    db.app.commit()
    contested = draft_representment(db.app, dispute_id, gateway, Retriever(None, None))
    db.app.commit()
    latest = dispute_steps.decision_of(db.app, dispute_id)
    status = db.owner.execute("SELECT status FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()[
        0
    ]
    db.owner.commit()

    assert decided["decision"] == "accept"
    assert accepted.status == NOT_CONTESTED and APPROVER_1 in accepted.message
    assert calls_after == calls_before
    assert contested.status != NOT_CONTESTED
    assert latest["detail"] == {"decision": "contest"} and latest["by"] == APPROVER_2
    assert status == "open"


def test_a_decision_is_refused_outside_the_window_without_a_reason_or_from_an_analyst(case):
    """Refused: an analyst, more than 48 hours left, after the deadline, a blank reason, an unknown decision.

    断るもの: アナリスト、残り 48 時間より多い、期限のあと、空の理由、知らない判断。
    """
    db, dispute_id, due_at, _, _ = case
    inside = due_at - timedelta(hours=1)

    def decide(who=APPROVER_1, decision="accept", reason="No evidence.", at=inside):
        """One decision. / 判断を 1 つ出す。"""
        return dispute_steps.decide(db.app, db.access, who, dispute_id, decision, reason, at)

    by_analyst = refusal(lambda: decide(who=ANALYST_1))
    early = refusal(lambda: decide(at=due_at - timedelta(hours=ESCALATION_HOURS + 1)))
    late = refusal(lambda: decide(at=due_at + timedelta(seconds=1)))
    blank = refusal(lambda: decide(reason="   "))
    with pytest.raises(ValueError, match="unknown decision"):
        decide(decision="postpone")
    kept = db.owner.execute("SELECT count(*) FROM dispute_steps").fetchone()[0]
    db.owner.commit()

    assert by_analyst == "The role required for this is missing."
    assert "not escalated yet" in early and str(ESCALATION_HOURS) in early
    assert "Record the reason and the loss instead" in late
    assert blank == "A decision needs its reason."
    assert kept == 0


def test_the_team_lead_records_a_missed_deadline_once_and_the_loss_is_the_disputes_amount(case, audit_of):
    """After the deadline an approver records the reason; the loss is copied from the dispute, never typed.

    Refused: before the deadline, a second record, an analyst, a reason that is not on the list.

    期限のあとに、承認者が理由を記録する。損失は、dispute から写す。人が打ち込むことはない。
    断るもの: 期限の前、2 回目の記録、アナリスト、一覧にない理由。
    """
    db, dispute_id, due_at, amount, currency = case
    after = due_at + timedelta(hours=2)

    def record(who=APPROVER_1, reason="merchant_did_not_answer", at=after):
        """One record. / 記録を 1 つ出す。"""
        return dispute_steps.record_overdue(db.app, db.access, who, dispute_id, reason, "Asked twice.", at)

    too_early = refusal(lambda: record(at=due_at - timedelta(minutes=1)))
    by_analyst = refusal(lambda: record(who=ANALYST_1))
    with pytest.raises(ValueError, match="unknown reason"):
        record(reason="forgot")
    record()
    db.app.commit()
    again = refusal(lambda: record(who=APPROVER_2))
    step = dispute_steps.steps_of(db.app, dispute_id)[-1]
    db.app.rollback()

    assert too_early == "The deadline has not passed."
    assert by_analyst == "The role required for this is missing."
    assert again == "The reason and the loss are already recorded."
    assert step["kind"] == "overdue_recorded" and step["by"] == APPROVER_1
    assert step["detail"] == {
        "reason": "merchant_did_not_answer",
        "loss": float(amount),
        "currency": currency,
    }
    recorded = audit_of(APPROVER_1, "dispute_step")[-1]
    assert recorded[3]["kind"] == "overdue_recorded" and recorded[3]["reason"] == "merchant_did_not_answer"


def test_the_database_keeps_the_rules_against_a_path_around_the_application(case):
    """Plain SQL as the application role writes no step; nobody changes one; a wrong role is refused.

    The escalation window in the database is the application's number.

    アプリ用の役割の素の SQL では、ステップを書けない。誰も、ステップを変えたり消したりできない。
    役割が違えば、関数が断る。データベースのエスカレーションの時間は、アプリの数字と同じ。
    """
    db, dispute_id, due_at, _, _ = case
    now = due_at - timedelta(days=5)
    dispute_steps.request_evidence(db.app, db.access, ANALYST_1, dispute_id, "", now)
    db.app.commit()

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.app.execute(
            "INSERT INTO dispute_steps (dispute_id, kind, by_user, at) VALUES (%s, 'decided', %s, %s)",
            (dispute_id, ANALYST_1, now),
        )
    db.app.rollback()
    with pytest.raises(psycopg.errors.RaiseException, match="cannot be changed or deleted"):
        db.owner.execute("UPDATE dispute_steps SET note = 'rewritten'")
    db.owner.rollback()
    with pytest.raises(psycopg.errors.RaiseException, match="cannot be changed or deleted"):
        db.owner.execute("DELETE FROM dispute_steps")
    db.owner.rollback()
    as_merchant = db.app.execute(
        "SELECT recorded, why FROM record_dispute_step(%s, %s, 'decided', %s, 'reason', %s)",
        (
            MERCHANT_A_USER,
            dispute_id,
            psycopg.types.json.Jsonb({"decision": "accept"}),
            due_at - timedelta(hours=1),
        ),
    ).fetchone()
    as_analyst = db.app.execute(
        "SELECT recorded, why FROM record_dispute_step(%s, %s, 'overdue_recorded', %s, '', %s)",
        (ANALYST_1, dispute_id, psycopg.types.json.Jsonb({"reason": "other"}), due_at + timedelta(hours=1)),
    ).fetchone()
    hours = db.app.execute("SELECT dispute_escalation_hours()").fetchone()[0]
    db.app.rollback()

    assert as_merchant == (
        False,
        "Only the team lead (an approver) decides on a dispute or records a missed deadline.",
    )
    assert as_analyst[0] is False and "team lead" in as_analyst[1]
    assert hours == ESCALATION_HOURS
