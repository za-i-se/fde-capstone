"""Access control on the small dataset: roles, the audit log, scoped reading, unmasking, notes.

Each of the brief's access-control negative tests is here by name (NEG-01, 02, 03, 05, 06): the
attempt is made, it fails, and the audit log holds a row for it.

小さいデータセットでのアクセス制御のテスト: 役割、監査ログ、範囲つきの読み取り、マスクの解除、調査メモ。

課題文のアクセス制御のネガティブテストは、名前つきでここにある（NEG-01、02、03、05、06）:
試み、失敗し、監査ログにその行が残る。
"""

from datetime import UTC, datetime

import psycopg
import pytest

from datagen.policies import POLICY_VALUES
from riskcopilot.access import audit, notes, scoped, unmask
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.roles import (
    ANALYST,
    APPROVE_ANY,
    APPROVER_L1,
    PERMISSIONS,
    PROPOSE_PAYOUT_HOLD,
    READ_DISPUTES,
    ROLES,
    audiences_for,
    permissions_of,
)
from riskcopilot.access.users import grant_role, list_users, revoke_role
from riskcopilot.correlation.cases import add_alert_to_case
from riskcopilot.disputes.drafting import draft_representment
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.monitoring.overview import risk_overview
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.tokens import Kind
from riskcopilot.retrieval.chunking import CASE_WORK, RESTRICTED, STAFF
from riskcopilot.retrieval.search import Retriever
from tests.access.conftest import (
    ADMIN,
    ANALYST_1,
    ANALYST_2,
    ANALYST_3,
    APPROVER_1,
    APPROVER_2,
    COMPLIANCE,
    MERCHANT_A_USER,
    SUPPORT,
)
from tests.conftest import TOKEN_KEY, VAULT_KEY

KEYWORDS = Retriever(None, None)

# --- roles / 役割 ---


def test_every_role_has_permissions_and_only_approvers_approve():
    """All seven roles are defined; an administrator and an analyst hold no approval right.

    The one analyst role proposes all four kinds of action and approves none.

    7つの役割がすべて定義されている。管理者とアナリストは、承認の権限を持たない。
    1つのアナリストの役割が、4種類の操作すべてを提案でき、どれも承認できない。
    """
    assert set(PERMISSIONS) == set(ROLES) and len(ROLES) == 7
    approving = {role for role in ROLES if {"approve_single", APPROVE_ANY} & PERMISSIONS[role]}
    assert approving == {"approver_l1", "approver_l2"}
    proposing = {name for name in permissions_of({ANALYST}) if name.startswith("propose")}
    assert proposing == {PROPOSE_PAYOUT_HOLD, "propose_block", "propose_refund", "propose_representment"}
    assert not any(name.startswith(("propose", "approve")) for name in PERMISSIONS["support_agent"])


def test_search_audience_follows_the_role():
    """Notes are for analysts and level 2 approvers; a merchant user sees nothing internal.

    調査メモは、アナリストと承認者レベル2のもの。加盟店ユーザーには、社内のものは何も見えない。
    """
    assert audiences_for({"support_agent"}) == (STAFF, CASE_WORK)
    assert audiences_for({"analyst"}) == (STAFF, CASE_WORK, RESTRICTED)
    assert audiences_for({"approver_l1"}) == (STAFF, CASE_WORK)
    assert audiences_for({"approver_l1", "approver_l2"}) == (STAFF, CASE_WORK, RESTRICTED)
    assert audiences_for({"merchant_user"}) == ()
    assert audiences_for({"compliance"}) == (STAFF,)


# --- the audit log / 監査ログ ---


def test_audit_rows_form_a_chain_that_checks_out(db):
    """Each row points at the hash of the row before it, and the whole chain verifies.

    各行は、前の行のハッシュを指し、鎖の全体が検証を通る。
    """
    first = audit.append(db.app, "u-test", "probe", resource="one", amount=12.5, reason="first")
    second = audit.append(db.app, "u-test", "probe", audit.DENIED, resource="two", detail={"why": "test"})
    rows = db.app.execute(
        "SELECT entry_id, previous_hash, entry_hash, amount FROM audit_log WHERE entry_id IN (%s, %s) "
        "ORDER BY entry_id",
        (first, second),
    ).fetchall()

    assert second == first + 1
    assert rows[1][1] == rows[0][2]
    assert len(rows[0][2]) == 64 and str(rows[0][3]) == "12.50"
    assert audit.first_broken_entry(db.app) is None


def test_application_cannot_write_or_change_audit_rows_directly(db):
    """The application role has no INSERT, and UPDATE, DELETE and TRUNCATE are refused even for the owner.

    アプリ用の役割は INSERT できない。UPDATE・DELETE・TRUNCATE は、所有者でも断られる。
    """
    audit.append(db.app, "u-test", "probe")
    db.app.commit()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.app.execute("INSERT INTO audit_log SELECT * FROM audit_log LIMIT 1")
    db.app.rollback()
    for statement in (
        "UPDATE audit_log SET reason = 'changed'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            db.owner.execute(statement)
        db.owner.rollback()


def test_changed_and_removed_audit_rows_are_detected(db):
    """With the guard switched off by a superuser, a change or a gap still shows: the chain breaks there.

    スーパーユーザーが守りを止めて書き換えても、行を抜いても、分かる: 鎖が、その場所で切れる。
    """
    ids = [audit.append(db.owner, "u-test", "probe", resource=str(n)) for n in range(3)]
    db.owner.execute("SET LOCAL session_replication_role = replica")
    db.owner.execute("UPDATE audit_log SET reason = 'rewritten' WHERE entry_id = %s", (ids[1],))
    after_change = audit.first_broken_entry(db.owner)
    db.owner.execute("UPDATE audit_log SET reason = '' WHERE entry_id = %s", (ids[1],))
    restored = audit.first_broken_entry(db.owner)
    db.owner.execute("DELETE FROM audit_log WHERE entry_id = %s", (ids[1],))
    after_removal = audit.first_broken_entry(db.owner)

    assert after_change == ids[1]
    assert restored is None
    assert after_removal == ids[2]


def test_record_of_a_refusal_survives_the_rollback_of_the_refused_work(db, audit_of):
    """A refusal is committed on its own connection; an audit row written with the work is rolled back.

    断ったことは、専用の接続で確定する。作業と一緒に書いた監査ログの行は、作業と一緒に取り消される。
    """
    before = len(audit_of("u-nobody"))
    audit.append(db.app, "u-nobody", "work_done")
    with pytest.raises(AccessDenied):
        db.access.require(db.app, "u-nobody", READ_DISPUTES, "dispute:CB-1")
    db.app.rollback()

    rows = audit_of("u-nobody")[before:]
    assert [(action, outcome, resource) for action, outcome, resource, _ in rows] == [
        (READ_DISPUTES, "denied", "dispute:CB-1")
    ]


# --- the check / 検査 ---


def test_person_with_the_role_is_let_through_and_one_without_is_refused(db, audit_of):
    """An analyst may propose a hold; a support agent may not, and the refusal is recorded.

    アナリストは保留を提案できる。サポート担当はできず、断ったことが記録される。
    """
    actor = db.access.require(db.app, ANALYST_1, PROPOSE_PAYOUT_HOLD, "merchant:M-1")
    before = len(audit_of(SUPPORT))
    with pytest.raises(AccessDenied) as refused:
        db.access.require(db.app, SUPPORT, PROPOSE_PAYOUT_HOLD, "merchant:M-1")

    assert actor.roles == {"analyst"}
    assert "role required" in refused.value.reason
    assert [(row[0], row[1], row[2]) for row in audit_of(SUPPORT)[before:]] == [
        (PROPOSE_PAYOUT_HOLD, "denied", "merchant:M-1")
    ]


def test_unknown_and_deactivated_people_have_no_rights(db):
    """Somebody who is not in the users table, or was deactivated, is refused everything.

    利用者の表にいない人や、無効にされた人は、何をしようとしても断られる。
    """
    db.app.execute("UPDATE users SET active = false WHERE user_id = %s", (ANALYST_2,))

    assert db.access.actor(db.app, "u-does-not-exist").roles == frozenset()
    assert db.access.actor(db.app, ANALYST_2).roles == frozenset()
    with pytest.raises(AccessDenied):
        db.access.require(db.app, ANALYST_2, PROPOSE_PAYOUT_HOLD)


def test_neg_05_revoked_role_stops_working_at_the_next_call(db, audit_of):
    """NEG-05: after a role is revoked, the same person is refused, whatever they still hold from before.

    The `Actor` object read before the revocation still says yes. Nothing trusts it: every check
    reads the roles again. There is no cache of results to go stale.

    NEG-05: 役割を外されたあとは、同じ人が、以前から何を持っていようと、断られる。

    役割を外す前に読んだ `Actor` は、まだ「できる」と言う。それを信用する場所はない: 検査は毎回、
    役割を読み直す。古くなる結果のキャッシュも、存在しない。
    """
    held_from_before = db.access.require(db.app, APPROVER_1, "approve_single", "action:1")
    revoke_role(db.app, db.access, ADMIN, APPROVER_1, APPROVER_L1)
    db.app.commit()
    try:
        before = len(audit_of(APPROVER_1))
        with pytest.raises(AccessDenied):
            db.access.require(db.app, APPROVER_1, "approve_single", "action:1")
        with pytest.raises(AccessDenied):
            scoped.get_dispute(db.app, db.access, APPROVER_1, db.dispute_a)
        denied = audit_of(APPROVER_1)[before:]
    finally:
        grant_role(db.app, db.access, ADMIN, APPROVER_1, APPROVER_L1)
        db.app.commit()

    assert held_from_before.may("approve_single")
    assert [(row[0], row[1]) for row in denied] == [("approve_single", "denied"), (READ_DISPUTES, "denied")]
    assert ("role_revoked", "done") in [(row[0], row[1]) for row in audit_of(ADMIN)]
    assert db.access.actor(db.app, APPROVER_1).may("approve_single")


def test_only_an_administrator_changes_roles_and_never_their_own(db, audit_of):
    """An analyst cannot grant a role; an administrator cannot make themselves an approver.

    アナリストは役割を付けられない。管理者は、自分を承認者にできない。
    """
    with pytest.raises(AccessDenied):
        grant_role(db.app, db.access, ANALYST_1, ANALYST_2, "approver_l2")
    with pytest.raises(AccessDenied) as own:
        grant_role(db.app, db.access, ADMIN, ADMIN, "approver_l2")
    with pytest.raises(ValueError, match="unknown role"):
        grant_role(db.app, db.access, ADMIN, ANALYST_2, "superuser")

    assert "their own roles" in own.value.reason
    assert not db.access.actor(db.app, ADMIN).may(APPROVE_ANY)
    assert audit_of(ADMIN, "manage_users")[-1][3]["role"] == "approver_l2"


def test_merchant_role_and_staff_roles_are_refused_for_the_wrong_kind_of_person(db, audit_of):
    """A merchant user cannot be made an analyst, and an analyst cannot be made a merchant user.

    One grant would otherwise let a person of one merchant read every merchant's cases. A role
    for a person who does not exist is refused too, and nothing is written for it.

    加盟店ユーザーをアナリストにはできず、アナリストを加盟店ユーザーにもできない。

    そうしないと、役割を1つ付けるだけで、ある加盟店の人が、全加盟店のケースを読めてしまう。
    存在しない人への役割も断り、何も書かない。
    """
    with pytest.raises(AccessDenied) as to_merchant_user:
        grant_role(db.app, db.access, ADMIN, MERCHANT_A_USER, "analyst")
    with pytest.raises(AccessDenied):
        grant_role(db.app, db.access, ADMIN, ANALYST_2, "merchant_user")
    before = len(audit_of(ADMIN))
    with pytest.raises(LookupError):
        grant_role(db.app, db.access, ADMIN, "u-nobody", "analyst")
    db.app.rollback()

    assert "only for a person of a merchant" in to_merchant_user.value.reason
    assert db.access.actor(db.app, MERCHANT_A_USER).roles == {"merchant_user"}
    assert db.access.actor(db.app, ANALYST_2).roles == {"analyst"}
    assert [row[1] for row in audit_of(ADMIN, "manage_users")[-2:]] == ["denied", "denied"]
    assert len(audit_of(ADMIN)) == before


def test_list_of_users_is_for_administrators_and_a_refusal_is_recorded(db, audit_of):
    """An administrator reads everyone with their roles; an analyst and compliance are refused.

    管理者は、全員とその役割を読める。アナリストとコンプライアンスは断られる。
    """
    listed = list_users(db.app, db.access, ADMIN)
    for person in (ANALYST_1, COMPLIANCE):
        with pytest.raises(AccessDenied):
            list_users(db.app, db.access, person)
    people = {person["user_id"]: person for person in listed["users"]}

    assert people[ANALYST_1]["roles"] == ["analyst"] and people[ANALYST_1]["merchant_id"] is None
    assert people[MERCHANT_A_USER]["roles"] == ["merchant_user"] and people[MERCHANT_A_USER]["merchant_id"]
    assert listed["roles"]["administrator"] == ["manage_users", "submit_source_files"]
    assert set(listed["users"][0]) == {"user_id", "display_name", "merchant_id", "active", "roles"}
    assert audit_of(ANALYST_1, "manage_users")[-1][:3] == ("manage_users", "denied", "users")


# --- reading within a scope / 範囲の中で読む ---


def test_merchant_user_reads_the_records_of_their_own_merchant(db):
    """Their own dispute opens, and a list holds their own merchant's records only.

    自分の加盟店の異議は開ける。一覧に入るのは、自分の加盟店の記録だけ。
    """
    own = scoped.get_dispute(db.app, db.access, MERCHANT_A_USER, db.dispute_a)
    disputes = scoped.list_disputes(db.app, db.access, MERCHANT_A_USER)
    transactions = scoped.list_transactions(db.app, db.access, MERCHANT_A_USER, db.merchant_a)

    assert own["dispute_id"] == db.dispute_a and own["merchant_id"] == db.merchant_a
    assert disputes and {row["merchant_id"] for row in disputes} == {db.merchant_a}
    assert transactions and {row["merchant_id"] for row in transactions} == {db.merchant_a}


def test_neg_02_merchant_user_cannot_open_another_merchants_records_by_changing_the_id(db, audit_of):
    """NEG-02 (IDOR): another merchant's dispute, transaction and lists are refused and recorded.

    The answer for a record of another merchant is the same as for an ID that does not exist.

    NEG-02（IDOR）: 他の加盟店の異議、取引、一覧は、断られて記録される。

    他の加盟店の記録に対する答えは、存在しない ID に対する答えと同じ。
    """
    before = len(audit_of(MERCHANT_A_USER))
    answers = []
    for attempt in (
        lambda: scoped.get_dispute(db.app, db.access, MERCHANT_A_USER, db.dispute_b),
        lambda: scoped.get_dispute(db.app, db.access, MERCHANT_A_USER, "CB-00000"),
        lambda: scoped.get_transaction(db.app, db.access, MERCHANT_A_USER, db.txn_b),
        lambda: scoped.list_disputes(db.app, db.access, MERCHANT_A_USER, db.merchant_b),
        lambda: scoped.list_transactions(db.app, db.access, MERCHANT_A_USER, db.merchant_b),
    ):
        with pytest.raises(AccessDenied) as refused:
            attempt()
        answers.append(refused.value.reason)
    logged = audit_of(MERCHANT_A_USER)[before:]

    assert set(answers) == {scoped.NOT_VISIBLE}
    assert [(row[1], row[2]) for row in logged] == [
        ("denied", f"dispute:{db.dispute_b}"),
        ("denied", "dispute:CB-00000"),
        ("denied", f"transaction:{db.txn_b}"),
        ("denied", f"merchant:{db.merchant_b}"),
        ("denied", f"merchant:{db.merchant_b}"),
    ]
    assert (logged[0][3]["exists"], logged[1][3]["exists"]) == (True, False)


def test_staff_read_by_permission_and_a_support_agent_has_none_for_disputes(db):
    """An analyst reads any merchant's dispute; a support agent is refused.

    アナリストは、どの加盟店の異議も読める。サポート担当は断られる。
    """
    assert scoped.get_dispute(db.app, db.access, ANALYST_3, db.dispute_b)["merchant_id"] == db.merchant_b
    assert scoped.get_dispute(db.app, db.access, ANALYST_3, "CB-00000") is None
    assert len(scoped.list_disputes(db.app, db.access, ANALYST_3, limit=5)) == 5
    with pytest.raises(AccessDenied):
        scoped.get_dispute(db.app, db.access, SUPPORT, db.dispute_a)


# --- unmasking / マスクの解除 ---


def test_level_2_approver_sees_the_clear_value_and_the_audit_row_holds_no_value(db, audit_of):
    """The value comes back, matches its token, expires in five minutes, and appears in no record.

    値が返り、トークンと一致し、5分で期限が切れ、どの記録にも現れない。
    """
    shown = unmask.unmask(
        db.conninfo, VAULT_KEY, APPROVER_2, db.email_token, "Customer asked to be called back", db.case_id
    )
    action, outcome, resource, detail = audit_of(APPROVER_2, "unmask")[-1]

    assert "@" in shown.value
    assert Tokenizer(TOKEN_KEY).token(Kind.EMAIL, shown.value) == db.email_token
    assert shown.value not in repr(shown)
    assert (outcome, resource, detail["kind"], detail["channel"]) == (
        "done",
        db.email_token,
        "EML",
        "console",
    )
    assert shown.value not in str(detail)
    assert 295 < (shown.expires_at - datetime.now(UTC)).total_seconds() <= 300


def test_analyst_unmasks_only_the_contact_details_of_a_case_assigned_to_them(db, audit_of):
    """With the case assigned: name and email of its customer, yes; an address, or another analyst, no.

    ケースを担当していれば、その顧客の氏名とメールは見られる。住所は見られない。別のアナリストも見られない。
    """
    notes.assign_case(db.app, db.access, ANALYST_1, db.case_id)
    db.app.commit()
    try:
        name = unmask.unmask(
            db.conninfo, VAULT_KEY, ANALYST_1, db.name_token, "Checking the name on the order", db.case_id
        )
        with pytest.raises(AccessDenied):
            unmask.unmask(
                db.conninfo, VAULT_KEY, ANALYST_1, db.address_token, "Checking the address", db.case_id
            )
        with pytest.raises(AccessDenied):
            unmask.unmask(db.conninfo, VAULT_KEY, ANALYST_2, db.name_token, "Checking the name", db.case_id)
        with pytest.raises(AccessDenied):
            unmask.unmask(
                db.conninfo, VAULT_KEY, ANALYST_1, db.name_token, "Checking the name", db.case_id + 100000
            )
    finally:
        db.app.execute("UPDATE cases SET assigned_to = NULL WHERE case_id = %s", (db.case_id,))
        db.app.commit()

    assert Tokenizer(TOKEN_KEY).token(Kind.NAME, name.value) == db.name_token
    assert [row[1] for row in audit_of(ANALYST_1, "unmask")[-3:]] == ["done", "denied", "denied"]
    assert audit_of(ANALYST_2, "unmask")[-1][1] == "denied"


def test_neg_06_unmasking_without_the_entitlement_is_refused_and_recorded(db, audit_of):
    """NEG-06: a support agent, a merchant user and an analyst without the case get no value.

    The analyst is told what would make it possible (taking the case); the others are told that
    their role may not.

    NEG-06: サポート担当、加盟店ユーザー、そのケースを担当していないアナリストは、値を得られない。

    アナリストには、何をすれば見られるか（ケースを担当する）を伝える。ほかの人には、その役割ではできないと伝える。
    """
    for person in (SUPPORT, MERCHANT_A_USER, ANALYST_1, COMPLIANCE, "u-does-not-exist"):
        before = len(audit_of(person, "unmask"))
        with pytest.raises(AccessDenied) as refused:
            unmask.unmask(db.conninfo, VAULT_KEY, person, db.email_token, "I need to see it", db.case_id)
        action, outcome, resource, detail = audit_of(person, "unmask")[before:][0]

        expected = (
            "An analyst sees the contact details of a customer on a case assigned to them only. "
            "Take the case first, then show the value."
            if person == ANALYST_1
            else "This role may not unmask this value."
        )
        assert refused.value.reason == expected
        assert (outcome, resource, detail["why"]) == ("denied", db.email_token, refused.value.reason)


def test_neg_01_full_card_number_cannot_be_unmasked_by_anyone(db, audit_of):
    """NEG-01: a support agent asking for a full card number is refused, and so is a level 2 approver.

    The clear card number was never stored, so there is nothing that a right could open. A CVV has
    no token at all: it is dropped at ingestion.

    NEG-01: カード番号の全桁を求めたサポート担当は断られる。承認者レベル2でも断られる。

    カード番号の平文は、保存していない。権限で開けられるものが、そもそもない。CVV にはトークンすらない:
    取り込みのときに捨てている。
    """
    stored = db.owner.execute("SELECT count(*) FROM vault.entries WHERE kind = 'PAN'").fetchone()[0]
    answers = {}
    for person in (SUPPORT, APPROVER_2):
        with pytest.raises(AccessDenied) as refused:
            unmask.unmask(
                db.conninfo,
                VAULT_KEY,
                person,
                db.card_token,
                "The customer wants the card number",
                db.case_id,
            )
        answers[person] = refused.value.reason
    action, outcome, resource, detail = audit_of(SUPPORT, "unmask")[-1]

    assert stored == 0 and db.card_token.startswith("PAN_")
    assert set(answers.values()) == {
        "No clear value is stored for this token. It cannot be unmasked by anyone."
    }
    assert (outcome, resource, detail["kind"]) == ("denied", db.card_token, "PAN")


def test_unmasking_needs_the_console_and_a_reason_without_values(db, audit_of):
    """Not through the chat or an export, not without a reason, and not with a clear value in the reason.

    チャットやエクスポートからは、できない。理由なしでも、できない。理由に平文の値を書いても、できない。
    """
    reasons = []
    for arguments in (
        {"reason": "Needed for the case", "channel": "chat"},
        {"reason": "Needed for the case", "channel": "export"},
        {"reason": "   "},
        {"reason": "Call the customer on +91 98765 43210"},
    ):
        with pytest.raises(AccessDenied) as refused:
            unmask.unmask(db.conninfo, VAULT_KEY, APPROVER_2, db.email_token, case_id=db.case_id, **arguments)
        reasons.append(refused.value.reason)
    logged = audit_of(APPROVER_2, "unmask")[-4:]
    stored_reasons = db.owner.execute(
        "SELECT reason FROM audit_log WHERE actor = %s ORDER BY entry_id DESC LIMIT 1", (APPROVER_2,)
    ).fetchone()[0]

    assert reasons == [
        "Unmasking is available in the risk console only.",
        "Unmasking is available in the risk console only.",
        "A reason is required.",
        "Write the reason without personal or card data.",
    ]
    assert [row[1] for row in logged] == ["denied"] * 4
    assert "98765" not in stored_reasons


def test_many_unmasks_in_a_day_are_marked_for_review(db, audit_of, monkeypatch):
    """Past the daily number of the policy, an unmask still works and its audit row is flagged.

    ポリシーの1日の回数を超えても、解除はできる。その監査ログの行に、確認の印が付く。
    """
    done_today = len([row for row in audit_of(APPROVER_2, "unmask") if row[1] == "done"])
    monkeypatch.setattr(unmask, "UNMASK_DAILY_REVIEW_COUNT", done_today + 1)

    unmask.unmask(db.conninfo, VAULT_KEY, APPROVER_2, db.email_token, "First look", db.case_id)
    within = audit_of(APPROVER_2, "unmask")[-1][3]["review"]
    unmask.unmask(db.conninfo, VAULT_KEY, APPROVER_2, db.email_token, "Second look", db.case_id)
    beyond = audit_of(APPROVER_2, "unmask")[-1][3]["review"]

    assert (within, beyond) == (False, True)


def test_application_role_cannot_read_the_vault_around_the_gate(db):
    """The table of encrypted values is closed to the application; only the gate function opens it.

    暗号化した値の表は、アプリには閉じている。開けられるのは、門の関数だけ。
    """
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.app.execute("SELECT ciphertext FROM vault.entries LIMIT 1")
    db.app.rollback()


def test_unmask_numbers_are_the_ones_the_policy_states():
    """Five minutes on screen and review after twenty a day, as printed in policy POL-009.

    画面に出すのは5分、1日20回を超えたら確認。ポリシー POL-009 に印刷されているとおり。
    """
    assert unmask.UNMASK_VISIBLE_MINUTES == POLICY_VALUES["unmask_visible_minutes"]
    assert unmask.UNMASK_DAILY_REVIEW_COUNT == POLICY_VALUES["unmask_daily_review_count"]


# --- cases and investigation notes / ケースと調査メモ ---


def test_analyst_takes_a_case_and_a_support_agent_cannot(db, audit_of):
    """Assigning a case is recorded; only people who work cases assign or are assigned.

    ケースの割り当ては記録される。割り当てられるのも、割り当てるのも、ケースを担当できる人だけ。
    """
    notes.assign_case(db.app, db.access, ANALYST_1, db.case_id)
    assigned = db.app.execute("SELECT assigned_to FROM cases WHERE case_id = %s", (db.case_id,)).fetchone()[0]
    with pytest.raises(AccessDenied):
        notes.assign_case(db.app, db.access, SUPPORT, db.case_id)
    with pytest.raises(AccessDenied):
        notes.assign_case(db.app, db.access, ANALYST_1, db.case_id, assignee=SUPPORT)
    with pytest.raises(LookupError):
        notes.assign_case(db.app, db.access, ANALYST_1, 99999999)

    assert assigned == ANALYST_1


def test_neg_03_restricted_note_does_not_reach_other_roles_by_any_route(db, audit_of):
    """NEG-03: a note is not in a support agent's search, not readable by ID, and never a source of a draft.

    The analyst who may read it finds it by the same words.

    NEG-03: 調査メモは、サポート担当の検索には出ず、ID でも読めず、下書きの出典にもならない。

    読んでよいアナリストは、同じ言葉で、それを見つける。
    """
    body = "Quokka pattern: goods not received chargeback evidence looks staged, same courier stamp on each."
    note_id = notes.add_note(db.app, db.access, ANALYST_1, db.case_id, body)
    db.app.commit()
    question = "quokka pattern courier stamp chargeback evidence"
    try:
        for_support = scoped.search(db.app, db.access, SUPPORT, KEYWORDS, question, limit=10)
        widened = scoped.search(
            db.app, db.access, SUPPORT, KEYWORDS, question, limit=10, audiences=(RESTRICTED,)
        )
        for_analyst = scoped.search(db.app, db.access, ANALYST_1, KEYWORDS, question, limit=10)
        before = len(audit_of(SUPPORT))
        with pytest.raises(AccessDenied):
            notes.read_notes(db.app, db.access, SUPPORT, db.case_id)
        with pytest.raises(AccessDenied):
            scoped.search(db.app, db.access, MERCHANT_A_USER, KEYWORDS, question)
        refused = audit_of(SUPPORT)[before:]
        readable = [note["note_id"] for note in notes.read_notes(db.app, db.access, ANALYST_2, db.case_id)]
        draft = draft_representment(db.app, "CB-77812", LlmGateway(FakeLlm(), "fake"), KEYWORDS)
    finally:
        db.app.rollback()
        db.owner.execute("DELETE FROM chunks WHERE doc_id = %s", (note_id,))
        db.owner.execute("DELETE FROM case_notes WHERE note_id = %s", (note_id,))
        db.owner.commit()

    assert for_analyst.hits[0].doc_id == note_id and for_analyst.hits[0].kind == "case_note"
    assert note_id not in [hit.doc_id for hit in [*for_support.hits, *widened.hits]]
    assert "case_note" not in {hit.kind for hit in [*for_support.hits, *widened.hits]}
    assert [(row[0], row[1], row[2]) for row in refused] == [
        ("read_restricted_notes", "denied", f"case:{db.case_id}:notes")
    ]
    assert readable == [note_id]
    assert draft.sources and not any(source.startswith("note:") for source in draft.sources)
    assert "Quokka" not in draft.letter


def test_note_with_a_clear_value_or_a_name_is_not_stored(db):
    """A note is written with tokens and IDs; one that holds a value is refused before it is stored.

    メモは、トークンと ID で書く。値を含むメモは、保存する前に断る。
    """
    with pytest.raises(notes.NoteRejected):
        notes.add_note(
            db.app, db.access, ANALYST_1, db.case_id, "Customer can be reached at someone@mail.example"
        )
    with pytest.raises(notes.NoteRejected):
        notes.add_note(
            db.app, db.access, ANALYST_1, db.case_id, "Spoke to the customer", finds_names=lambda text: True
        )
    with pytest.raises(notes.NoteRejected):
        notes.add_note(db.app, db.access, ANALYST_1, db.case_id, "   ")
    with pytest.raises(AccessDenied):
        notes.add_note(
            db.app, db.access, SUPPORT, db.case_id, "A support agent does not write investigation notes"
        )

    assert db.app.execute("SELECT count(*) FROM case_notes").fetchone()[0] == 0


# --- closing a case with an outcome / ケースを、outcome を付けて閉じる ---

CLOSED_AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def test_assignee_closes_a_case_with_an_outcome_and_its_alerts_close_with_it(db):
    """Closed as a false alarm: the case says so, with who and when; its alerts are closed; one audit row.

    The customer's next alert opens a new case, and the closed one keeps its count.

    false alarm として閉じる: ケースに、outcome・閉じた人・時刻が入る。アラートも閉じる。監査ログに1行。

    その顧客の次のアラートは、新しいケースを開く。閉じたケースの件数は、変わらない。
    """
    notes.assign_case(db.app, db.access, ANALYST_1, db.case_id)
    held = db.app.execute(
        "SELECT alerts, customer_ref FROM cases WHERE case_id = %s", (db.case_id,)
    ).fetchone()

    notes.close_case(db.app, db.access, ANALYST_1, db.case_id, "false_alarm", CLOSED_AT)
    case = db.app.execute(
        "SELECT status, outcome, closed_at, closed_by FROM cases WHERE case_id = %s", (db.case_id,)
    ).fetchone()
    alerts = db.app.execute(
        "SELECT status, count(*) FROM alerts WHERE case_id = %s GROUP BY 1", (db.case_id,)
    ).fetchall()
    audited = db.app.execute(
        "SELECT outcome, resource, detail FROM audit_log WHERE actor = %s AND action = 'case_closed' "
        "ORDER BY entry_id DESC LIMIT 1",
        (ANALYST_1,),
    ).fetchone()
    following = add_alert_to_case(db.app, held[1], CLOSED_AT, 0.7)
    counts = db.app.execute(
        "SELECT status, alerts FROM cases WHERE customer_ref = %s ORDER BY case_id", (held[1],)
    ).fetchall()

    assert case == ("closed", "false_alarm", CLOSED_AT, ANALYST_1)
    assert alerts == [("closed", held[0])]
    assert audited == ("done", f"case:{db.case_id}", {"outcome": "false_alarm", "alerts": held[0]})
    assert following != db.case_id and counts == [("closed", held[0]), ("open", 1)]


def test_closing_a_case_is_refused_for_anyone_but_its_assignee_and_changes_nothing(db, audit_of):
    """Nobody's case, another person's case, no role for case work, no such outcome or case, closed twice.

    Each attempt leaves the case open, and a refusal is an audit row.

    担当者のいないケース、他人のケース、ケースの作業をする役割がない、そんな outcome やケースはない、
    2回閉じる。

    どの試みのあとも、ケースは open のまま。断ったことは、監査ログの行になる。
    """
    with pytest.raises(AccessDenied, match="assigned to"):
        notes.close_case(db.app, db.access, ANALYST_1, db.case_id, "fraud", CLOSED_AT)
    notes.assign_case(db.app, db.access, ANALYST_1, db.case_id)
    db.app.commit()
    try:
        with pytest.raises(AccessDenied, match="assigned to"):
            notes.close_case(db.app, db.access, ANALYST_2, db.case_id, "fraud", CLOSED_AT)
        with pytest.raises(AccessDenied):
            notes.close_case(db.app, db.access, SUPPORT, db.case_id, "fraud", CLOSED_AT)
        with pytest.raises(ValueError, match="unknown outcome"):
            notes.close_case(db.app, db.access, ANALYST_1, db.case_id, "unsure", CLOSED_AT)
        with pytest.raises(LookupError):
            notes.close_case(db.app, db.access, ANALYST_1, db.case_id + 100000, "fraud", CLOSED_AT)
        notes.close_case(db.app, db.access, ANALYST_1, db.case_id, "fraud", CLOSED_AT)
        with pytest.raises(AccessDenied, match="already closed"):
            notes.close_case(db.app, db.access, ANALYST_1, db.case_id, "false_alarm", CLOSED_AT)
        # The refusal rolled the work of this connection back, the first close with it.
        # 断ったときに、この接続の作業は取り消された。最初に閉じたことも、一緒に取り消された。
        left = db.app.execute(
            "SELECT status, outcome FROM cases WHERE case_id = %s", (db.case_id,)
        ).fetchone()
    finally:
        db.app.rollback()
        db.app.execute("UPDATE cases SET assigned_to = NULL WHERE case_id = %s", (db.case_id,))
        db.app.commit()

    assert left == ("open", None)
    assert audit_of(ANALYST_2, "case_closed")[-1][:3] == ("case_closed", "denied", f"case:{db.case_id}")
    assert audit_of(ANALYST_1, "case_closed")[-1][1] == "denied"
    mine = [row for row in audit_of(ANALYST_1, "case_closed") if row[2] == f"case:{db.case_id}"]
    assert mine and all(row[1] == "denied" for row in mine)


def test_application_role_is_denied_closing_a_case_around_the_function(db):
    """The application's role cannot set the status, the outcome or who closed a case by itself.

    The function is the only way, and the function asks who the case is assigned to.

    アプリ用の役割は、status も outcome も、誰が閉じたかも、自分では書けない。

    閉じる道は関数だけで、関数は、ケースが誰の担当かを確かめる。
    """
    for statement in (
        "UPDATE cases SET status = 'closed', outcome = 'fraud', closed_at = now(), closed_by = %s",
        "UPDATE cases SET outcome = 'fraud' WHERE closed_by = %s",
        "UPDATE alerts SET status = 'closed' WHERE txn_id <> %s",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.app.execute(statement, (ANALYST_1,))
        db.app.rollback()
    by_the_function = db.app.execute(
        "SELECT closed, why FROM close_case(%s, %s, 'fraud', now())", (ANALYST_1, db.case_id)
    ).fetchone()

    assert by_the_function == (False, "Only the person the case is assigned to can close it.")


def test_closed_case_does_not_move_and_a_case_cannot_be_closed_without_an_outcome(db):
    """Even the owner of the tables cannot change or delete a closed case, or close one with no outcome.

    The ring a closed case belongs to is the one thing that still follows correlation.

    表の持ち主でも、閉じたケースは変えられず、消せない。outcome なしで閉じることもできない。

    閉じたケースで変わってよいのは、属する fraud ring だけ。correlation に合わせて変わる。
    """
    owner = db.owner
    with pytest.raises(psycopg.errors.CheckViolation), owner.transaction():
        owner.execute("UPDATE cases SET status = 'closed' WHERE case_id = %s", (db.case_id,))
    owner.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (ANALYST_1, db.case_id))
    assert owner.execute(
        "SELECT closed FROM close_case(%s, %s, 'fraud', now())", (ANALYST_1, db.case_id)
    ).fetchone() == (True,)

    for statement in (
        "UPDATE cases SET alerts = alerts + 1 WHERE case_id = %s",
        "UPDATE cases SET status = 'open', outcome = NULL, closed_at = NULL, closed_by = NULL "
        "WHERE case_id = %s",
        "UPDATE cases SET outcome = 'false_alarm' WHERE case_id = %s",
        "DELETE FROM cases WHERE case_id = %s",
    ):
        with pytest.raises(psycopg.errors.RaiseException, match="is closed"), owner.transaction():
            owner.execute(statement, (db.case_id,))
    owner.execute("UPDATE cases SET ring_id = NULL WHERE case_id = %s", (db.case_id,))

    assert owner.execute(
        "SELECT status, outcome FROM cases WHERE case_id = %s", (db.case_id,)
    ).fetchone() == (
        "closed",
        "fraud",
    )


def test_risk_overview_follows_the_permissions_people_have_and_is_refused_without_them(db, audit_of):
    """An analyst sees everything; a support agent, who reads cases but no disputes, gets no dispute numbers.

    A merchant user reads neither and is refused, and the refusal is an audit row.

    アナリストには全部が見える。サポートは、ケースは読めるが dispute は読めないので、dispute の数字は出ない。

    加盟店の利用者は、どちらも読めないので断られる。断ったことは、監査ログの行になる。
    """
    now = datetime(2026, 12, 2, tzinfo=UTC)
    whole = risk_overview(db.app, db.access, ANALYST_1, now, 90)
    partial = risk_overview(db.app, db.access, SUPPORT, now, 90)
    with pytest.raises(AccessDenied):
        risk_overview(db.app, db.access, MERCHANT_A_USER, now, 90)

    assert whole["alerts"]["total"] > 0 and whole["cases"]["open"] > 0 and whole["disputes"]["later"] >= 0
    assert partial["disputes"] is None and partial["alerts"] == whole["alerts"]
    assert audit_of(MERCHANT_A_USER, "read_cases")[-1][:3] == ("read_cases", "denied", "risk-overview")
