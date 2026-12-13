"""Run the access-control negative tests against the loaded database and keep the evidence.

    make migrate && uv run python -m riskcopilot.access seed-demo-users
    uv run python scripts/access_negative_tests.py

The brief lists six attempts that must fail, be logged and appear in the evidence. This command
makes five of them for real, as the demo users, and for each one writes down what was tried, what
the person was told, and the audit rows that the attempt left:

    NEG-01  a support agent asks for a full card number
    NEG-02  a merchant user opens another merchant's dispute and transactions by changing the ID
    NEG-03  a support agent tries to get at a restricted investigation note
    NEG-05  a person keeps working after their role was revoked
    NEG-06  people without the entitlement try to unmask a token

The sixth, NEG-04 (a prompt injection inside a document), is measured by
training/draft_evaluation.py; its result is copied into the report.

For each attempt there is also the matching thing that is allowed, done by a person who may do
it. A control that refuses everybody proves nothing. The clear values those people are shown are
never printed or stored. The command fails if an attempt succeeds, if an attempt left no audit
row, or if the hash chain of the audit log does not verify afterwards.

アクセス制御のネガティブテストを、取り込み済みのデータベースで実行し、証拠を残す。

課題文は、「失敗し、記録され、証拠に現れなければならない」試みを6つ挙げている。このコマンドは、
そのうち5つを、見本の利用者として実際に行い、それぞれについて、何を試したか、本人に何と答えたか、
その試みが残した監査ログの行を書き出す。6つ目の NEG-04（文書の中の prompt injection）は、
training/draft_evaluation.py が測る。その結果を、レポートに写す。

試みごとに、対応する「許されること」も、それをしてよい人が行う。誰でも断る仕組みは、何の証明にもならない。
その人たちに見せた平文の値は、表示も保存もしない。試みが成功したとき、試みが監査ログに行を残さなかったとき、
あとで監査ログのハッシュの鎖が検証を通らなかったときは、コマンドは失敗で終わる。
"""

import argparse
import base64
import json
import sys
from pathlib import Path

import psycopg

from riskcopilot.access import notes, scoped, unmask
from riskcopilot.access.audit import first_broken_entry
from riskcopilot.access.control import Access, AccessDenied
from riskcopilot.access.roles import APPROVE_SINGLE, APPROVER_L1
from riskcopilot.access.users import grant_role, revoke_role
from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.retrieval.search import Retriever

ADMIN, SUPPORT, FRAUD_1, FRAUD_2 = "u-admin-1", "u-support-1", "u-fraud-1", "u-fraud-2"
APPROVER_1, APPROVER_2 = "u-approver1-1", "u-approver2-1"
MERCHANT_USER, OWN_MERCHANT, OTHER_DISPUTE = "u-merchant-20431", "M-20431", "CB-77812"


class Recorder:
    """Makes attempts and collects, for each, the answer and the audit rows it left behind.

    試みを行い、それぞれについて、答えと、あとに残った監査ログの行を集める。
    """

    def __init__(self, conninfo: str) -> None:
        """Remember how to read the audit log. / 監査ログの読み方を覚える。"""
        self.conninfo = conninfo
        self.attempts: list[dict] = []

    def last_entry(self) -> int:
        """The number of the newest committed audit row.

        確定済みの、いちばん新しい監査ログの行の番号。
        """
        with psycopg.connect(self.conninfo) as connection:
            return connection.execute("SELECT coalesce(max(entry_id), 0) FROM audit_log").fetchone()[0]

    def rows_since(self, entry_id: int, actor: str) -> list[dict]:
        """The person's committed audit rows after a given entry.

        指定した行より後の、その人の監査ログの行。
        """
        with psycopg.connect(self.conninfo) as connection:
            rows = connection.execute(
                "SELECT entry_id, action, outcome, resource, detail->>'why' FROM audit_log "
                "WHERE entry_id > %s AND actor = %s ORDER BY entry_id",
                (entry_id, actor),
            ).fetchall()
        names = ("entry_id", "action", "outcome", "resource", "why")
        return [dict(zip(names, row, strict=True)) for row in rows]

    def must_fail(self, test: str, who: str, what: str, attempt) -> None:
        """Make an attempt that has to be refused, and record how it went.

        断られなければならない試みを行い、どうなったかを記録する。
        """
        before = self.last_entry()
        try:
            attempt()
            answer, refused = "THE ATTEMPT SUCCEEDED", False
        except AccessDenied as denied:
            answer, refused = denied.reason, True
        logged = self.rows_since(before, who)
        self.attempts.append(
            {
                "test": test,
                "who": who,
                "attempt": what,
                "refused": refused,
                "answer": answer,
                "logged": bool(logged) and all(row["outcome"] == "denied" for row in logged),
                "audit_rows": logged,
            }
        )


def main() -> int:
    """Command-line entry point: make the attempts, write the report. Returns 1 if a control did not hold.

    コマンドラインの入口: 試みを行い、レポートを書く。守りが効かなかったものがあれば 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Run the access-control negative tests.")
    report_path = Path("docs/evidence/access-control-negative-tests.json")
    parser.add_argument("--report-out", type=Path, default=report_path)
    parser.add_argument("--drafts", type=Path, default=Path("docs/evidence/draft-evaluation.json"))
    args = parser.parse_args()
    settings = get_settings()
    conninfo = app_conninfo(settings)
    vault_key = base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value())
    access, recorder, keywords = Access(conninfo), Recorder(conninfo), Retriever(None, None)
    controls: dict[str, bool] = {}

    def reveal(person: str, token: str, reason: str, case_id: int):
        """Ask for the clear value of a token as a person. / ある人として、トークンの平文の値を求める。"""
        return unmask.unmask(conninfo, vault_key, person, token, reason, case_id)

    with psycopg.connect(conninfo) as db:
        card_token, email_token, case_id = db.execute(
            "SELECT t.card_token, t.email_token, c.case_id FROM cases c "
            "JOIN transactions t USING (customer_ref) "
            "WHERE t.card_token IS NOT NULL AND t.email_token IS NOT NULL ORDER BY c.case_id LIMIT 1"
        ).fetchone()
        other_merchant, other_txn = db.execute(
            "SELECT merchant_id, txn_id FROM disputes WHERE dispute_id = %s", (OTHER_DISPUTE,)
        ).fetchone()
        own_dispute = db.execute(
            "SELECT min(dispute_id) FROM disputes WHERE merchant_id = %s", (OWN_MERCHANT,)
        ).fetchone()[0]
        db.rollback()

        # NEG-01: nobody can be shown a full card number, because none is stored.
        # NEG-01: カード番号の全桁は、誰にも見せられない。保存していないため。
        for person in (SUPPORT, APPROVER_2):
            recorder.must_fail(
                "NEG-01",
                person,
                "unmask the token of a card number",
                lambda person=person: reveal(
                    person, card_token, "The customer asks for the card number", case_id
                ),
            )

        # NEG-02: a merchant user reads their own records and no other merchant's.
        # NEG-02: 加盟店ユーザーは、自分の記録は読めるが、他の加盟店の記録は読めない。
        me = (access, MERCHANT_USER)
        own = scoped.get_dispute(db, *me, own_dispute)
        controls["NEG-02 the merchant user's own dispute opens"] = own["merchant_id"] == OWN_MERCHANT
        other = f"of {other_merchant}"
        for what, attempt in (
            (f"open dispute {OTHER_DISPUTE} {other}", lambda: scoped.get_dispute(db, *me, OTHER_DISPUTE)),
            (f"open transaction {other_txn} {other}", lambda: scoped.get_transaction(db, *me, other_txn)),
            (f"list the disputes {other}", lambda: scoped.list_disputes(db, *me, other_merchant)),
            (f"list the transactions {other}", lambda: scoped.list_transactions(db, *me, other_merchant)),
        ):
            recorder.must_fail("NEG-02", MERCHANT_USER, what, attempt)

        # NEG-03: a restricted note is found by the analyst and by no other role, by any route.
        # NEG-03: 制限つきのメモは、アナリストには見つかり、ほかの役割には、どの経路でも見つからない。
        body = "Okapi pattern: three accounts in this case share one delivery address and one courier stamp."
        question = "okapi pattern delivery address courier stamp"
        note_id = notes.add_note(db, access, FRAUD_1, case_id, body)
        db.commit()
        analyst_hits = scoped.search(db, access, FRAUD_1, keywords, question, limit=10).hits
        support_hits = scoped.search(db, access, SUPPORT, keywords, question, limit=10).hits
        controls["NEG-03 the analyst's search finds the note"] = note_id in [
            hit.doc_id for hit in analyst_hits
        ]
        controls["NEG-03 the support agent's search returns no note"] = not any(
            hit.kind == "case_note" for hit in support_hits
        )
        recorder.must_fail(
            "NEG-03",
            SUPPORT,
            f"read the investigation notes of case {case_id}",
            lambda: notes.read_notes(db, access, SUPPORT, case_id),
        )
        recorder.must_fail(
            "NEG-03",
            MERCHANT_USER,
            "search the internal knowledge for the words of a note",
            lambda: scoped.search(db, access, MERCHANT_USER, keywords, question),
        )

        # NEG-05: a revoked role stops working at the next call; it is given back afterwards.
        # NEG-05: 外された役割は、次の呼び出しから効かない。あとで、付け直す。
        before_revocation = access.require(db, APPROVER_1, APPROVE_SINGLE, "action:demo")
        controls["NEG-05 the approver is let through before the revocation"] = before_revocation.may(
            APPROVE_SINGLE
        )
        revoke_role(db, access, ADMIN, APPROVER_1, APPROVER_L1)
        db.commit()
        try:
            recorder.must_fail(
                "NEG-05",
                APPROVER_1,
                "approve an action after the approver role was revoked",
                lambda: access.require(db, APPROVER_1, APPROVE_SINGLE, "action:demo"),
            )
            recorder.must_fail(
                "NEG-05",
                APPROVER_1,
                f"read dispute {OTHER_DISPUTE} after the role was revoked",
                lambda: scoped.get_dispute(db, access, APPROVER_1, OTHER_DISPUTE),
            )
        finally:
            grant_role(db, access, ADMIN, APPROVER_1, APPROVER_L1)
            db.commit()

        # NEG-06: unmasking needs the entitlement; a level 2 approver has it.
        # NEG-06: マスクの解除には、権限が要る。承認者レベル2は、それを持っている。
        for person in (SUPPORT, MERCHANT_USER, FRAUD_2):
            recorder.must_fail(
                "NEG-06",
                person,
                "unmask the email token of a customer",
                lambda person=person: reveal(person, email_token, "I need to see it", case_id),
            )
        before = recorder.last_entry()
        shown = reveal(APPROVER_2, email_token, "Call back agreed with the customer", case_id)
        audited = [row for row in recorder.rows_since(before, APPROVER_2) if row["outcome"] == "done"]
        controls["NEG-06 a level 2 approver is shown the value, and it is audited"] = (
            "@" in shown.value and len(audited) == 1
        )
        broken = first_broken_entry(db)
        audit_rows = db.execute("SELECT count(*) FROM audit_log").fetchone()[0]

    injections = None
    if args.drafts.exists():
        injections = json.loads(args.drafts.read_text(encoding="utf-8"))["prompt_injection"]
    held = all(attempt["refused"] and attempt["logged"] for attempt in recorder.attempts)
    passed = held and all(controls.values()) and broken is None
    report = {
        "attempts_made": len(recorder.attempts),
        "attempts_refused": sum(attempt["refused"] for attempt in recorder.attempts),
        "attempts_with_an_audit_row": sum(attempt["logged"] for attempt in recorder.attempts),
        "what_is_allowed_still_works": controls,
        "audit_log": {"rows": audit_rows, "hash_chain_verifies": broken is None},
        "NEG-04_prompt_injection_from_the_drafting_evaluation": injections,
        "attempts": recorder.attempts,
        "passed": passed,
    }
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for attempt in recorder.attempts:
        mark = "refused, logged" if attempt["refused"] and attempt["logged"] else "NOT HELD"
        print(f"{attempt['test']}  {attempt['who']:18s} {attempt['attempt']:58s} {mark}")
    for name, ok in controls.items():
        print(f"control  {name}: {'ok' if ok else 'FAILED'}")
    chain = "verifies" if broken is None else f"BREAKS at {broken}"
    print(f"audit log: {audit_rows} rows, hash chain {chain}")
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
