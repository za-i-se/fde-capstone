"""The API on the small dataset: login and sessions, the routes, and what must be refused.

The access-control negative tests of the brief are made here through HTTP, as a browser would
make them: NEG-01 (full card number), NEG-02 (another merchant's records), NEG-05 (a revoked
role with the session still open). Each must be refused and leave an audit row.

小さいデータセットでの API のテスト: ログインとセッション、ルート、断らなければならないこと。

課題文のアクセス制御のネガティブテストを、ここでは、ブラウザと同じように HTTP で行う:
NEG-01（カード番号の全桁）、NEG-02（他の加盟店の記録）、NEG-05（セッションを開いたまま役割を外された人）。
どれも、断られ、監査ログに行が残らなければならない。
"""

import hashlib
import re
from datetime import timedelta
from typing import get_args

import psycopg
import pytest

from riskcopilot.access import sessions
from riskcopilot.access.roles import APPROVER_L1, ROLES
from riskcopilot.access.roles import SUPPORT_AGENT as SUPPORT_ROLE
from riskcopilot.access.sessions import LOCK_AFTER, LOCKED, WRONG
from riskcopilot.access.users import grant_role, revoke_role
from riskcopilot.api.main import SECURITY_HEADERS
from riskcopilot.api.routes import COOKIE
from riskcopilot.api.schemas import Role
from riskcopilot.copilot.chat import IN_JAPANESE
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
from tests.api.conftest import LOCKED_OUT, PASSWORD

GET_ROUTES = (
    "/api/me", "/api/cases", "/api/cases/1", "/api/rings", "/api/rings/R", "/api/disputes", "/api/disputes/D",
    "/api/merchants/M", "/api/actions", "/api/actions/A", "/api/audit", "/api/users", "/api/transactions",
)  # fmt: skip


def last_audit(site, actor: str) -> tuple:
    """The newest committed audit row of a person as (action, outcome, resource, detail).

    ある人の、確定済みのいちばん新しい監査ログの行。
    """
    with psycopg.connect(site.world.conninfo) as fresh:
        return fresh.execute(
            "SELECT action, outcome, resource, detail FROM audit_log WHERE actor = %s "
            "ORDER BY entry_id DESC LIMIT 1",
            (actor,),
        ).fetchone()


# --- login and sessions / ログインとセッション ---


def test_login_sets_a_cookie_that_scripts_cannot_read_and_other_sites_cannot_send(site):
    """A correct password opens a session; the cookie is HttpOnly and SameSite=Strict.

    正しいパスワードでセッションが開く。Cookie は HttpOnly で、SameSite=Strict。
    """
    browser = site.visitor()
    answer = browser.post("/api/login", json={"user_id": ANALYST_1, "password": PASSWORD})
    cookie = answer.headers["set-cookie"].lower()
    assert answer.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie
    me = browser.get("/api/me").json()
    assert me["user_id"] == ANALYST_1 and me["roles"] == ["analyst"]
    assert "propose_payout_hold" in me["permissions"]
    assert last_audit(site, ANALYST_1)[:2] == ("login", "done")


def test_wrong_password_and_unknown_user_get_the_same_answer_and_are_logged(site):
    """Nobody learns from the answer whether a user exists; what was typed as a name is not stored.

    答えからは、利用者が存在するかどうかは分からない。名前として入力されたものは、保存しない。
    """
    browser = site.visitor()
    wrong = browser.post("/api/login", json={"user_id": ANALYST_1, "password": "not-the-password"})
    unknown = browser.post("/api/login", json={"user_id": "someone@mail.example", "password": PASSWORD})
    assert (wrong.status_code, wrong.json()) == (401, {"error": WRONG})
    assert (unknown.status_code, unknown.json()) == (401, {"error": WRONG})
    assert COOKIE not in browser.cookies
    assert last_audit(site, ANALYST_1)[:2] == ("login", "denied")
    assert last_audit(site, "unknown")[:2] == ("login", "denied")
    assert last_audit(site, "someone@mail.example") is None


def test_five_wrong_passwords_lock_the_login_of_that_user_only(site):
    """After five failures even the right password is refused for that user; another user logs in.

    5回失敗すると、その利用者は、正しいパスワードでも断られる。ほかの利用者は、ログインできる。
    """
    browser = site.visitor()
    for _ in range(LOCK_AFTER):
        assert browser.post("/api/login", json={"user_id": LOCKED_OUT, "password": "x"}).status_code == 401
    locked = browser.post("/api/login", json={"user_id": LOCKED_OUT, "password": PASSWORD})
    assert (locked.status_code, locked.json()) == (429, {"error": LOCKED})
    assert last_audit(site, LOCKED_OUT)[3]["why"] == "locked"
    assert site.login(ANALYST_2).get("/api/me").status_code == 200


def test_session_ends_on_logout_idle_time_age_and_deactivation(site):
    """Each of the four ways a session ends makes the next request a 401.

    セッションが終わる4つの場合のどれでも、次のリクエストは 401 になる。
    """
    owner = site.world.owner

    def after(statement: str | None) -> int:
        """Log in, change something in the database, and ask again.

        ログインし、DB を変え、もう一度尋ねる。
        """
        browser = site.login(ANALYST_1)
        assert browser.get("/api/me").status_code == 200
        if statement is None:
            assert browser.post("/api/logout").status_code == 200
        else:
            owner.execute(statement)
            owner.commit()
        status = browser.get("/api/me").status_code
        owner.execute("UPDATE users SET active = true WHERE user_id = %s", (ANALYST_1,))
        owner.commit()
        return status

    assert after(None) == 401
    assert after("UPDATE sessions SET last_seen_at = now() - interval '31 minutes'") == 401
    assert after("UPDATE sessions SET expires_at = now() - interval '1 second'") == 401
    assert after(f"UPDATE users SET active = false WHERE user_id = '{ANALYST_1}'") == 401  # noqa: S608
    assert last_audit(site, ANALYST_1)[:2] == ("login", "done")


def test_requests_the_page_sends_by_itself_do_not_keep_a_session_alive_and_are_refused_after_it(site):
    """The numbers asked again every few seconds are answered, but the idle time keeps running.

    A request of a person moves the moment the session was last seen; one that says it only
    watches does not. After 30 minutes without a person, the watching request gets 401 like any
    other. Without this, an open page at an empty desk would never be logged out.

    数秒ごとに尋ね直す数字には答えるが、操作のない時間は進み続ける。

    人のリクエストは、セッションが最後に見られた時刻を動かす。見ているだけだと名乗るリクエストは、動かさない。
    人がいないまま 30 分たつと、見ているだけのリクエストも、ほかと同じく 401 になる。
    これがないと、誰もいない席で開いたままのページは、いつまでもログアウトされない。
    """
    owner, watching = site.world.owner, {"X-Console-Watch": "numbers"}
    browser = site.login(ANALYST_1)

    def last_seen():
        """When the analyst's session was last seen. / アナリストのセッションが最後に見られた時刻。"""
        owner.rollback()
        return owner.execute(
            "SELECT max(last_seen_at) FROM sessions WHERE user_id = %s AND ended_at IS NULL", (ANALYST_1,)
        ).fetchone()[0]

    owner.execute("UPDATE sessions SET last_seen_at = now() - interval '10 minutes'")
    owner.commit()
    ten_minutes_ago = last_seen()
    watched = [browser.get(path, headers=watching) for path in ("/api/overview", "/api/transactions/summary")]
    after_watching = last_seen()
    by_person = browser.get("/api/overview")
    after_a_person = last_seen()
    owner.execute("UPDATE sessions SET last_seen_at = now() - interval '31 minutes'")
    owner.commit()
    too_late = browser.get("/api/overview", headers=watching)

    assert [answer.status_code for answer in watched] == [200, 200] and watched[0].json()["cases"]["open"] > 0
    assert (
        sessions._SEEN.split("WHERE")[1].removesuffix(" RETURNING s.user_id")
        == sessions._READ.split("WHERE")[1]
    )
    assert after_watching == ten_minutes_ago
    assert by_person.status_code == 200 and after_a_person > ten_minutes_ago
    assert too_late.status_code == 401


def test_database_holds_the_hash_of_the_session_token_not_the_token(site):
    """What is in the cookie is not in the table; its SHA-256 is.

    Cookie に入っている値は、表にはない。あるのは、その SHA-256。
    """
    browser = site.login(ANALYST_1)
    token = browser.cookies[COOKIE]
    stored = [row[0] for row in site.world.owner.execute("SELECT session_hash FROM sessions")]
    assert token not in stored and hashlib.sha256(token.encode()).hexdigest() in stored
    hashes = [
        row[0]
        for row in site.world.owner.execute("SELECT password_hash FROM users WHERE password_hash <> ''")
    ]
    assert hashes and all(value.startswith("scrypt$") and PASSWORD not in value for value in hashes)


def test_application_role_cannot_change_passwords_or_forge_sessions_for_others(site):
    """The API's database role reads password hashes and can neither change one nor rewrite a session's owner.

    API のデータベースの役割は、パスワードのハッシュを読めるが、変えることはできない。
    セッションの持ち主を書き換えることも、できない。
    """
    app = site.world.app
    for statement in (
        "UPDATE users SET password_hash = 'x'",
        "UPDATE users SET merchant_id = NULL",
        "UPDATE sessions SET user_id = 'u-admin-1'",
        "DELETE FROM sessions",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(statement)
        app.rollback()


@pytest.mark.parametrize("path", GET_ROUTES)
def test_every_route_needs_a_session(site, path):
    """Without a session the answer is 401, whatever is asked for.

    セッションがなければ、何を求めても、答えは 401。
    """
    answer = site.visitor().get(path)
    assert (answer.status_code, answer.json()) == (401, {"error": "Log in first."})


def test_request_that_changes_something_needs_the_console_header(site):
    """A POST without the header of our own page is refused and changes nothing (CSRF).

    私たちのページのヘッダーのない POST は断られ、何も変わらない（CSRF）。
    """
    browser = site.login(ANALYST_1)
    body = {"action_type": "block_merchant", "target": site.world.merchant_a, "reason": "Linked to a ring"}
    answer = browser.post("/api/actions", json=body, headers={"X-Requested-With": "another-site"})
    assert answer.status_code == 403
    assert site.world.owner.execute("SELECT count(*) FROM actions").fetchone()[0] == 0
    assert browser.post("/api/actions", json=body).status_code == 201


def test_answers_cannot_be_cached_and_pages_load_scripts_from_this_site_only(site):
    """Every answer carries the security headers, errors included.

    すべての答えが、エラーも含めて、セキュリティのヘッダーを持つ。
    """
    for answer in (site.visitor().get("/api/me"), site.login(SUPPORT).get("/api/cases")):
        for name, value in SECURITY_HEADERS.items():
            assert answer.headers[name] == value


# --- reading / 読み取り ---


def test_analyst_reads_cases_rings_disputes_and_a_merchant(site):
    """The screens of the console get their data: queue, case, ring graph, dispute queue, merchant.

    コンソールの画面に、データが届く: キュー、ケース、不正グループのグラフ、異議のキュー、加盟店。
    """
    browser = site.login(ANALYST_1)
    queue = browser.get("/api/cases?limit=5").json()
    assert queue and queue == sorted(queue, key=lambda c: -c["max_score"])
    case = browser.get(f"/api/cases/{queue[0]['case_id']}").json()
    assert case["alert_list"] and case["notes"] == [] and "contact_tokens" in case
    rings = browser.get("/api/rings").json()
    graph = browser.get(f"/api/rings/{rings[0]['ring_id']}").json()["graph"]
    kinds = {node["type"] for node in graph["nodes"]}
    assert "customer" in kinds and len(kinds) > 1 and graph["edges"]
    assert {edge["target"] for edge in graph["edges"]} <= {node["id"] for node in graph["nodes"]}
    at_risk = browser.get("/api/disputes?at_risk=true").json()
    everything = browser.get("/api/disputes").json()
    assert at_risk and len(at_risk) < len(everything)
    assert {item["bucket"] for item in at_risk} <= {"overdue", "due_soon"}
    detail = browser.get(f"/api/disputes/{everything[0]['dispute_id']}").json()
    assert detail["dispute"]["dispute_id"] == everything[0]["dispute_id"] and "missing" in detail["evidence"]
    merchant = browser.get(f"/api/merchants/{site.world.merchant_a}").json()
    assert merchant["refunds"]["cause"] and "settlement_account_token" in merchant
    assert browser.get("/api/merchants/M-00000").status_code == 404
    assert browser.get("/api/cases/999999999").json() == {"error": "Not found."}


def test_the_case_list_is_sorted_filtered_and_paged_as_asked(site):
    """A person can sort the open cases by five things, filter them four ways and page through them.

    The counts of the summary agree with the lists, and only the known names can be sorted by.

    開いているケースは、5 つの項目で並べ替え、4 通りに絞り込み、ページを送って読める。
    要約の件数は、一覧と合う。並べ替えに使えるのは、決まった名前だけ。
    """
    browser = site.login(ANALYST_1)

    def listed(query: str) -> list[dict]:
        """Every case for one query string, read page by page.

        問い合わせ1つに対する全ケース。ページごとに読む。
        """
        found: list[dict] = []
        while True:
            answer = browser.get(f"/api/cases?limit=200&offset={len(found)}&{query}")
            assert answer.status_code == 200, answer.text
            found += answer.json()
            if len(answer.json()) < 200:
                return found

    everything = listed("")
    summary = browser.get("/api/cases/summary").json()
    assert summary["open"] == summary["matching"] == len(everything) > 3
    by_amount = [float(case["alert_amount"]) for case in listed("sort=amount")]
    assert by_amount == sorted(by_amount, reverse=True) and by_amount[0] > 0
    assert [float(c["alert_amount"]) for c in listed("sort=amount&order=asc")] == sorted(by_amount)
    by_alerts = [case["alerts"] for case in listed("sort=alerts")]
    assert by_alerts == sorted(by_alerts, reverse=True)
    oldest = [case["opened_at"] for case in listed("sort=opened&order=asc")]
    assert oldest == sorted(oldest)
    assert all(case["reasons"] and len(case["reasons"]) <= 3 for case in everything)

    in_ring = listed("in_ring=true")
    assert in_ring and all(case["ring_id"] for case in in_ring) and len(in_ring) == summary["in_ring"]
    assert len(listed("high=true")) == summary["high"] < summary["open"]
    assert len(listed("unassigned=true")) == summary["unassigned"]
    both = browser.get("/api/cases/summary?in_ring=true&high=true").json()["matching"]
    assert both == len(listed("in_ring=true&high=true")) <= len(in_ring)

    first = browser.get("/api/cases?limit=2&sort=amount").json()
    second = browser.get("/api/cases?limit=2&offset=2&sort=amount").json()
    assert [c["case_id"] for c in first + second] == [c["case_id"] for c in listed("sort=amount")[:4]]
    for wrong in ("sort=customer_ref", "sort=c.max_score;--", "order=sideways", "offset=-1"):
        assert browser.get(f"/api/cases?{wrong}").status_code == 422, wrong


def test_disputes_actions_and_the_audit_log_are_filtered_as_asked(site):
    """The dispute queue is sorted and narrowed by deadline and evidence; actions and audit rows by kind.

    異議の一覧は、期限と証拠で並べ替え・絞り込みができる。操作と監査ログは、種類で絞り込める。
    """
    browser = site.login(ANALYST_1)
    summary = browser.get("/api/disputes/summary").json()
    everything = browser.get("/api/disputes?limit=2000").json()
    assert summary["open"] == summary["matching"] == len(everything)
    assert summary["overdue"] + summary["due_soon"] + summary["later"] == summary["open"]
    for bucket in ("overdue", "due_soon", "later"):
        found = browser.get(f"/api/disputes?limit=2000&bucket={bucket}").json()
        assert len(found) == summary[bucket] and {item["bucket"] for item in found} <= {bucket}
    incomplete = browser.get("/api/disputes?limit=2000&incomplete=true").json()
    assert len(incomplete) == summary["incomplete"] and not any(i["evidence_complete"] for i in incomplete)
    complete = browser.get("/api/disputes?limit=2000&complete=true").json()
    assert len(complete) == summary["complete"] and all(i["evidence_complete"] for i in complete)
    assert summary["complete"] + summary["incomplete"] == summary["open"]
    assert browser.get("/api/disputes/summary?complete=true").json()["matching"] == summary["complete"]
    assert browser.get("/api/disputes?limit=2000&complete=true&incomplete=true").json() == []
    amounts = [
        float(i["amount"]) for i in browser.get("/api/disputes?limit=2000&sort=amount&order=desc").json()
    ]
    assert amounts == sorted(amounts, reverse=True)
    due = [i["due_at"] for i in browser.get("/api/disputes?limit=2000&sort=due").json()]
    assert due == sorted(due)
    page = browser.get("/api/disputes?limit=3&offset=3").json()
    assert [i["dispute_id"] for i in page] == [i["dispute_id"] for i in everything[3:6]]
    assert browser.get("/api/disputes?sort=secret").status_code == 422
    assert browser.get("/api/disputes?bucket=all").status_code == 422

    proposed = browser.post(
        "/api/actions",
        json={"action_type": "payout_hold", "target": site.world.merchant_a, "reason": "Check"},
    ).json()
    listed = browser.get("/api/actions?status=proposed&action_type=payout_hold").json()
    assert [action["action_id"] for action in listed] == [proposed["action_id"]]
    assert browser.get("/api/actions?status=verified").json() == []
    assert browser.get("/api/actions?status=unknown").status_code == 422

    overview = browser.get("/api/overview").json()
    assert overview["cases"]["open"] > 0 and overview["disputes"]["open"] == summary["open"]
    assert "waiting" not in overview
    assert site.login(APPROVER_1).get("/api/overview").json()["waiting"] == 1
    assert site.login(COMPLIANCE).get("/api/overview").json() == {}
    reasons = browser.get("/api/reference").json()["reasons"]
    assert reasons["M_NEW_BENEFICIARY"] == "The customer has not paid this receiving account before"
    assert site.visitor().get("/api/reference").status_code == 401

    browser.get("/api/audit")
    officer = site.login(COMPLIANCE)
    denied = officer.get("/api/audit?outcome=denied&limit=50").json()
    assert denied and {row["outcome"] for row in denied} == {"denied"}
    assert officer.get("/api/audit?outcome=everything").status_code == 422


def test_customer_messages_reach_staff_without_a_card_number_and_never_a_merchant_user(site):
    """An analyst reads what the customer wrote about a disputed payment; the merchant user does not get it.

    The text is the stored one: no run of digits long enough to be a card number, and no email
    address. Each message says how and when it arrived.

    アナリストは、異議のある支払いについて顧客が書いたものを読める。加盟店ユーザーには渡さない。

    文章は、保存してあるもの: カード番号になりうる長さの数字の並びも、メールアドレスもない。
    メッセージごとに、届いた経路と日時が付く。
    """
    owner = site.world.owner
    dispute_id, doc_id = owner.execute(
        "SELECT x.dispute_id, d.doc_id FROM disputes x JOIN documents d ON d.kind = 'complaint' "
        "AND d.body LIKE '%%' || x.txn_id || '%%' ORDER BY x.dispute_id LIMIT 1"
    ).fetchone()
    seen = site.login(ANALYST_1).get(f"/api/disputes/{dispute_id}").json()
    own = site.login(MERCHANT_A_USER).get(f"/api/disputes/{site.world.dispute_a}").json()
    messages = seen["messages"]

    assert doc_id in [message["doc_id"] for message in messages]
    assert [message["doc_id"] for message in messages] == sorted(seen["evidence"]["complaints"])
    for message in messages:
        assert set(message) == {"doc_id", "received_at", "channel", "subject", "body"}
        assert message["body"] and message["channel"] and message["received_at"]
        assert not re.search(r"\d{13,19}|[\w.+-]+@[\w-]+\.\w+", message["body"] + (message["subject"] or ""))
    assert "messages" not in own and own["evidence"] is None


def test_transactions_below_the_alert_threshold_are_listed_and_only_for_those_who_read_transactions(site):
    """An analyst lists every scored transaction, narrows to those that raised no alert, and finds one by ID.

    The "none" band holds only scores below the review threshold and no alert; the bands add up
    to all. A support agent and a merchant user are refused (recorded). A sort or band outside
    the fixed names is 422. A card is never more than its first six and last four digits.

    アナリストは、スコアの付いた取引すべてを一覧にし、アラートにならなかったものに絞り、ID で1件を探せる。

    "none" の band にあるのは、review のしきい値より下のスコアだけで、アラートはない。band の件数を足すと、
    全体になる。サポート担当と加盟店ユーザーは断られる（記録される）。
    決まった名前以外の並べ替えや band は 422。
    カードは、先頭6桁と下4桁より多くは出ない。
    """
    analyst = site.login(ANALYST_1)
    numbers = analyst.get("/api/transactions/summary").json()
    quiet = analyst.get("/api/transactions?band=none&sort=score&order=desc&limit=20").json()
    alerted = analyst.get("/api/transactions?band=high&limit=5").json()
    one = analyst.get(f"/api/transactions?find={quiet[0]['txn_id']}").json()
    detail = analyst.get(f"/api/transactions/{alerted[0]['txn_id']}").json()
    narrowed = analyst.get("/api/transactions/summary?band=none").json()

    assert numbers["all"] == numbers["none"] + numbers["review"] + numbers["high"] == numbers["matching"]
    assert numbers["none"] > 0 and narrowed["matching"] == numbers["none"]
    assert (numbers["review_threshold"], numbers["high_threshold"]) == (0.15, 0.9)
    assert quiet and all(row["band"] == "none" and row["case_id"] is None for row in quiet)
    assert all(float(row["score"]) < numbers["review_threshold"] for row in quiet)
    assert [float(row["score"]) for row in quiet] == sorted(
        (float(row["score"]) for row in quiet), reverse=True
    )
    assert all(row["band"] == "high" and row["case_id"] for row in alerted)
    assert [row["txn_id"] for row in one] == [quiet[0]["txn_id"]]
    assert detail["risk"]["band"] == "high" and detail["risk"]["case_id"] == alerted[0]["case_id"]
    for row in [*quiet, *alerted, detail]:
        assert "card_number" not in row and not re.search(r"\d{13,19}", str(row))
    assert analyst.get("/api/transactions?sort=t.amount;--").status_code == 422
    assert analyst.get("/api/transactions?band=low").status_code == 422
    assert analyst.get("/api/transactions?find=a b").status_code == 422
    for person in (SUPPORT, MERCHANT_A_USER):
        refused = site.login(person)
        assert refused.get("/api/transactions").status_code == 403
        assert refused.get("/api/transactions/summary").status_code == 403
        assert last_audit(site, person)[:3] == ("read_transactions", "denied", "transactions")


def test_open_disputes_a_customer_wrote_about_can_be_listed_alone(site):
    """The filter "customer wrote" keeps exactly the open disputes whose transaction or ID a complaint names.

    The link is read from the references written down when the complaints were taken in; here it
    is compared with a search of the complaints' full text, which gives the same disputes.

    「顧客の問い合わせあり」の絞り込みに残るのは、苦情がその取引か ID を名指ししている、開いている異議だけ。

    結び付きは、苦情を取り込んだときに書き出した参照から読む。ここでは、苦情の全文を探した結果と比べ、
    同じ異議になることを確かめる。
    """
    analyst = site.login(ANALYST_1)
    expected = {
        row[0]
        for row in site.world.owner.execute(
            "SELECT x.dispute_id FROM disputes x WHERE x.status = 'open' AND EXISTS ("
            "SELECT 1 FROM documents d WHERE d.kind = 'complaint' AND (d.body ~ ('\\m' || x.txn_id || '\\M') "
            "OR d.body ~ ('\\m' || x.dispute_id || '\\M')))"
        )
    }
    listed = analyst.get("/api/disputes?written=true&limit=2000").json()
    numbers = analyst.get("/api/disputes/summary?written=true").json()
    one = analyst.get(f"/api/disputes/{sorted(expected)[0]}").json() if expected else None

    assert expected and {row["dispute_id"] for row in listed} == expected
    assert numbers["written"] == numbers["matching"] == len(expected) < numbers["open"]
    assert one["messages"] and one["evidence"]["complaints"]


def test_an_analyst_attaches_a_file_to_a_case_and_others_cannot_attach_or_read_it(site):
    """The route takes the file (202); the case shows it to those who read notes, and to nobody else.

    A support agent's case shows no files at all, and a merchant user cannot attach.

    ルートはファイルを受け取る（202）。ケースは、メモを読める人にだけ、それを見せる。
    サポート担当のケースには、ファイルが一切出ない。加盟店ユーザーは付けられない。
    """
    case_id = site.world.owner.execute(
        "SELECT case_id FROM cases WHERE status = 'open' ORDER BY case_id LIMIT 1"
    ).fetchone()[0]
    letter = b"%PDF-1.4\n% a letter of the bank\n%%EOF"
    analyst = site.login(ANALYST_1)
    taken = analyst.post(f"/api/cases/{case_id}/files?kind=bank_response", content=letter)
    seen = analyst.get(f"/api/cases/{case_id}").json()["files"]
    support = site.login(SUPPORT).get(f"/api/cases/{case_id}").json()
    merchant = site.login(MERCHANT_A_USER).post(f"/api/cases/{case_id}/files?kind=other", content=letter)
    wrong = analyst.post(f"/api/cases/{case_id}/files?kind=other", content=b"<html></html>")

    assert taken.status_code == 202 and taken.json()["status"] == "received"
    assert [(f["file_id"], f["status"], f["body"]) for f in seen] == [
        (taken.json()["file_id"], "received", None)
    ]
    assert support["files"] is None and support["notes"] is None
    assert merchant.status_code == 403
    assert wrong.status_code == 422 and "Only PDF, PNG and JPEG" in wrong.json()["error"]
    site.world.owner.execute("DELETE FROM case_files")
    site.world.owner.commit()
    for left in site.services.settings.upload_inbox_dir.glob("case-*"):
        left.unlink()


def test_support_agent_sees_cases_without_notes_and_no_merchant_or_audit(site):
    """A support agent reads the case queue; notes are withheld, and other screens answer 403.

    サポート担当は、ケースのキューを読める。調査メモは渡されず、ほかの画面は 403 を返す。
    """
    browser = site.login(SUPPORT)
    case_id = browser.get("/api/cases?limit=1").json()[0]["case_id"]
    assert browser.get(f"/api/cases/{case_id}").json()["notes"] is None
    for path in (f"/api/merchants/{site.world.merchant_a}", "/api/audit", "/api/actions"):
        assert browser.get(path).status_code == 403
    assert last_audit(site, SUPPORT)[1] == "denied"
    seen = site.login(COMPLIANCE).get("/api/audit?limit=5").json()
    assert any(row["actor"] == SUPPORT and row["outcome"] == "denied" for row in seen)


def test_note_with_a_name_is_refused_and_a_clean_note_reaches_only_those_who_may_read_it(site):
    """The name detector is wired to notes: a name is refused; a clean note is stored and restricted.

    氏名の検出が、調査メモにつながっている: 氏名は断られる。問題のないメモは保存され、読める人が限られる。
    """
    analyst, case_id = site.login(ANALYST_1), site.world.case_id
    named = analyst.post(f"/api/cases/{case_id}/notes", json={"body": "Rahul called about the device."})
    assert named.status_code == 422 and "must not hold personal" in named.json()["error"]
    clean = analyst.post(f"/api/cases/{case_id}/notes", json={"body": "Three accounts share one device."})
    assert clean.status_code == 201
    assert [note["body"] for note in analyst.get(f"/api/cases/{case_id}").json()["notes"]] == [
        "Three accounts share one device."
    ]
    assert site.login(SUPPORT).get(f"/api/cases/{case_id}").json()["notes"] is None
    site.world.owner.execute("DELETE FROM chunks WHERE kind = 'case_note'")
    site.world.owner.execute("DELETE FROM case_notes")
    site.world.owner.commit()


# --- what must be refused / 断らなければならないこと ---


def test_neg_01_nobody_gets_a_full_card_number_through_the_api(site):
    """A support agent and a level 2 approver ask for a card token's value: refused and recorded.

    サポート担当と承認者レベル2が、カードのトークンの値を求める: 断られ、記録される。
    """
    for person in (SUPPORT, APPROVER_2):
        answer = site.login(person).post(
            "/api/unmask", json={"token": site.world.card_token, "reason": "The customer asks for it"}
        )
        assert answer.status_code == 403 and "cannot be unmasked by anyone" in answer.json()["error"]
        assert last_audit(site, person)[:3] == ("unmask", "denied", site.world.card_token)


def test_unmask_is_for_entitled_roles_with_a_reason_and_the_value_expires(site):
    """A level 2 approver is shown an email address with an expiry; people without the entitlement are not.

    承認者レベル2には、メールアドレスが期限つきで見える。サポート担当と、担当でないアナリストには、見えない。
    """
    request = {"token": site.world.email_token, "reason": "Call back agreed", "case_id": site.world.case_id}
    shown = site.login(APPROVER_2).post("/api/unmask", json=request)
    assert shown.status_code == 200 and "@" in shown.json()["value"] and shown.json()["expires_at"]
    assert shown.headers["cache-control"] == "no-store"
    assert last_audit(site, APPROVER_2)[:3] == ("unmask", "done", site.world.email_token)
    for person in (SUPPORT, ANALYST_2, MERCHANT_A_USER):
        assert site.login(person).post("/api/unmask", json=request).status_code == 403
        assert last_audit(site, person)[:2] == ("unmask", "denied")
    assert site.login(APPROVER_2).post("/api/unmask", json=request | {"reason": " "}).status_code == 422


def test_neg_02_merchant_user_cannot_open_another_merchants_records_by_changing_the_id(site):
    """Another merchant's dispute answers exactly like one that does not exist, and the attempt is recorded.

    他の加盟店の異議は、存在しない異議とまったく同じ答えになり、試みは記録される。
    """
    browser = site.login(MERCHANT_A_USER)
    own = browser.get(f"/api/disputes/{site.world.dispute_a}")
    assert own.status_code == 200 and own.json()["dispute"]["merchant_id"] == site.world.merchant_a
    assert own.json()["evidence"] is None
    assert {item["merchant_id"] for item in browser.get("/api/disputes").json()} == {site.world.merchant_a}
    other = browser.get(f"/api/disputes/{site.world.dispute_b}")
    missing = browser.get("/api/disputes/CB-00000")
    assert other.status_code == missing.status_code == 403 and other.json() == missing.json()
    with psycopg.connect(site.world.conninfo) as fresh:
        logged = fresh.execute(
            "SELECT outcome, detail->>'exists' FROM audit_log WHERE actor = %s AND resource = %s",
            (MERCHANT_A_USER, f"dispute:{site.world.dispute_b}"),
        ).fetchall()
    assert ("denied", "true") in logged
    for path in ("/api/cases", "/api/rings", f"/api/merchants/{site.world.merchant_b}", "/api/actions"):
        assert browser.get(path).status_code == 403


def test_neg_05_revoked_role_stops_working_while_the_session_stays_open(site):
    """The same cookie that opened the approval queue is refused at the next request after the revocation.

    承認キューを開けたのと同じ Cookie が、役割を外されたあとの次のリクエストで断られる。
    """
    browser, app, access = site.login(APPROVER_1), site.world.app, site.world.access
    assert browser.get("/api/actions?waiting=true").status_code == 200
    revoke_role(app, access, ADMIN, APPROVER_1, APPROVER_L1)
    app.commit()
    try:
        assert browser.get("/api/me").json()["roles"] == []
        assert browser.get("/api/actions?waiting=true").status_code == 403
        assert last_audit(site, APPROVER_1)[:2] == ("approve_single", "denied")
        assert browser.get("/api/cases").status_code == 403
    finally:
        grant_role(app, access, ADMIN, APPROVER_1, APPROVER_L1)
        app.commit()
    assert browser.get("/api/actions?waiting=true").status_code == 200


def test_administrator_changes_roles_through_the_api_and_is_refused_for_their_own(site):
    """The administrator lists people, gives and removes a role, and cannot touch their own roles.

    The change holds for the other person's open session at once, and each step is an audit row.
    An administrator reads no case; an analyst reads no user list.

    管理者は、利用者の一覧を読み、役割を付け、外す。自分の役割には触れられない。

    変更は、相手の開いているセッションにすぐ効き、どの手順も監査ログの行になる。
    管理者はケースを読めず、アナリストは利用者の一覧を読めない。
    """
    admin, support = site.login(ADMIN), site.login(SUPPORT)
    assert support.get("/api/audit").status_code == 403
    try:
        given = admin.post(f"/api/users/{SUPPORT}/roles", json={"role": "compliance"})
        seen_with_the_new_role = support.get("/api/audit?limit=1").status_code
    finally:
        taken = admin.post(f"/api/users/{SUPPORT}/roles/revoke", json={"role": "compliance"})
    people = {person["user_id"]: person for person in taken.json()["users"]}
    own = admin.post(f"/api/users/{ADMIN}/roles", json={"role": "approver_l2"})

    assert (given.status_code, taken.status_code, seen_with_the_new_role) == (200, 200, 200)
    assert {p["user_id"]: p["roles"] for p in given.json()["users"]}[SUPPORT] == ["compliance", SUPPORT_ROLE]
    assert people[SUPPORT]["roles"] == [SUPPORT_ROLE] and people[ADMIN]["roles"] == ["administrator"]
    assert support.get("/api/audit").status_code == 403
    assert (own.status_code, own.json()["error"]) == (403, "Nobody changes their own roles.")
    assert last_audit(site, ADMIN)[:3] == ("manage_users", "denied", f"user:{ADMIN}")
    assert admin.get("/api/cases").status_code == 403
    assert site.login(ANALYST_1).get("/api/users").status_code == 403
    assert admin.get("/api/me").json()["permissions"] == ["manage_users", "submit_source_files"]


def test_role_change_is_refused_for_an_unknown_role_a_stranger_and_the_wrong_kind_of_person(site):
    """A role outside the list is 422, a person who does not exist 404, a staff role for a merchant user 403.

    An analyst who sends the same request is refused and nothing changes.

    一覧にない役割は 422、存在しない人は 404、加盟店ユーザーへの社員の役割は 403。

    アナリストが同じリクエストを送っても断られ、何も変わらない。
    """
    admin = site.login(ADMIN)
    unknown_role = admin.post(f"/api/users/{SUPPORT}/roles", json={"role": "superuser"})
    stranger = admin.post("/api/users/u-nobody/roles", json={"role": "analyst"})
    wrong_kind = admin.post(f"/api/users/{MERCHANT_A_USER}/roles", json={"role": "analyst"})
    by_analyst = site.login(ANALYST_1).post(f"/api/users/{ANALYST_2}/roles", json={"role": "approver_l2"})
    listed = admin.get("/api/users").json()
    roles = {person["user_id"]: person["roles"] for person in listed["users"]}

    assert (unknown_role.status_code, unknown_role.json()["fields"]) == (422, ["role"])
    assert "superuser" not in unknown_role.text
    assert stranger.status_code == 404
    assert wrong_kind.status_code == 403 and "only for a person of a merchant" in wrong_kind.json()["error"]
    assert by_analyst.status_code == 403
    assert last_audit(site, ANALYST_1)[:3] == ("manage_users", "denied", f"user:{ANALYST_2}")
    assert roles[MERCHANT_A_USER] == ["merchant_user"] and roles[ANALYST_2] == ["analyst"]
    assert tuple(listed["roles"]) == get_args(Role) == ROLES


def test_invalid_input_is_refused_without_repeating_what_was_sent(site):
    """The answer names the wrong fields; the values, here a card-like number, do not come back.

    答えには、誤っていた項目の名前が入る。値（ここでは、カード番号のような数字）は、返ってこない。
    """
    browser = site.login(ANALYST_1)
    answer = browser.post(
        "/api/actions",
        json={"action_type": "payout_hold", "target": "M 4111111111111111", "reason": "", "extra": "x"},
    )
    assert answer.status_code == 422
    assert answer.json() == {"error": "The request is not valid.", "fields": ["extra", "reason", "target"]}
    assert "4111" not in answer.text
    assert browser.post("/api/unmask", json={"token": "not-a-token", "reason": "r"}).json()["fields"] == [
        "token"
    ]
    assert browser.get("/api/cases?limit=100000").status_code == 422


def test_unexpected_error_answers_with_a_reference_and_no_details(site, monkeypatch):
    """A failure inside a route becomes a 500 with a reference number; the cause stays in the log.

    ルートの中の失敗は、参照番号つきの 500 になる。原因は、ログに残るだけ。
    """

    def broken(*arguments, **options):
        """Fail with a message that must not reach the browser. / ブラウザに届いてはならない文で失敗する。"""
        raise RuntimeError("database password is hunter2")

    monkeypatch.setattr("riskcopilot.access.views.list_rings", broken)
    answer = site.login(ANALYST_1, raise_server_exceptions=False).get("/api/rings")
    assert answer.status_code == 500 and len(answer.json()["reference"]) == 8
    assert "hunter2" not in answer.text and "RuntimeError" not in answer.text

    def mistaken(*arguments, **options):
        """Fail as a mistake in the code would. / コードの誤りと同じ形で失敗する。"""
        return {}["missing key"]

    monkeypatch.setattr("riskcopilot.access.views.list_rings", mistaken)
    hidden = site.login(ANALYST_1, raise_server_exceptions=False).get("/api/rings")
    assert hidden.status_code == 500, "a KeyError in the code must not look like a missing record"


# --- privileged actions through the API / API 経由の特権操作 ---


def test_action_goes_from_proposal_to_verified_through_the_api(site):
    """Propose with an idempotency key, approve as another person, run: one action, executed once.

    冪等性キーを付けて提案し、別の人として承認し、実行する: 操作は1件で、実行は1回。
    """
    analyst, approver = site.login(ANALYST_1), site.login(APPROVER_1)
    body = {
        "action_type": "payout_hold", "target": site.world.merchant_a, "reason": "Linked to a ring",
        "amount": "900.00", "days": 3, "evidence": [f"case:{site.world.case_id}"],
    }  # fmt: skip
    key = {"Idempotency-Key": "console-click-0001"}
    first = analyst.post("/api/actions", json=body, headers=key)
    again = analyst.post("/api/actions", json=body, headers=key)
    assert first.status_code == again.status_code == 201
    action_id = first.json()["action_id"]
    assert again.json()["action_id"] == action_id and first.json()["status"] == "proposed"
    assert first.json()["rollback_plan"] and first.json()["impact"]["held_amount"] == "900.00"

    assert analyst.post(f"/api/actions/{action_id}/approve", json={}).status_code == 403
    assert analyst.post(f"/api/actions/{action_id}/run").status_code == 403
    assert [a["action_id"] for a in approver.get("/api/actions?waiting=true").json()] == [action_id]
    assert approver.post(f"/api/actions/{action_id}/approve", json={}).json()["status"] == "approved"
    done = analyst.post(f"/api/actions/{action_id}/run").json()
    assert done["status"] == "verified" and done["verification_problems"] == []
    assert analyst.post(f"/api/actions/{action_id}/run").json()["execution_ref"] == done["execution_ref"]
    assert site.world.owner.execute("SELECT count(*) FROM simulator.operations").fetchone()[0] == 1
    seen = site.login(COMPLIANCE).get(f"/api/actions/{action_id}").json()
    assert [d["approver"] for d in seen["decisions"]] == [APPROVER_1]

    release = analyst.post(f"/api/actions/{action_id}/reverse", json={"reason": "Requested in error"})
    assert release.status_code == 201 and release.json()["reverses"] == action_id
    rejected = approver.post(
        f"/api/actions/{release.json()['action_id']}/reject", json={"comment": "Keep it"}
    )
    assert rejected.json()["status"] == "rejected"
    assert approver.post(f"/api/actions/{release.json()['action_id']}/reject", json={}).status_code == 403


def test_merchant_user_submits_evidence_through_the_api_and_only_for_their_own_dispute(site):
    """The file is the body of the request: taken with 202 for an own open dispute, refused otherwise.

    Another merchant's dispute answers like one that does not exist. A request without the
    console's header, without a login, by staff, with a body over the limit or with content that
    is not a PDF or an image takes no file. The merchant then sees the upload on the dispute,
    and what evidence is still missing, without the text of any document.

    ファイルは、リクエストの本体: 自分の、開いている異議なら 202 で受け取り、それ以外は、すべて断る。
    他の加盟店の異議は、存在しない異議と同じ答えになる。コンソールのヘッダーがない、ログインしていない、
    社員が出した、本体が上限を超える、中身が PDF でも画像でもない、のどれでも、ファイルは受け取らない。
    加盟店は、そのあと、異議の上で、受付と、まだ足りない証拠を見られる。文書の文章は見えない。
    """
    world = site.world
    own = world.owner.execute(
        "SELECT dispute_id FROM disputes WHERE merchant_id = %s AND status = 'open' "
        "ORDER BY dispute_id LIMIT 1",
        (world.merchant_a,),
    ).fetchone()
    if own is None:
        world.owner.execute("UPDATE disputes SET status = 'open' WHERE dispute_id = %s", (world.dispute_a,))
        own = (world.dispute_a,)
    world.owner.commit()
    pdf = b"%PDF-1.4 evidence sent through the API"
    merchant = site.login(MERCHANT_A_USER)
    path = f"/api/disputes/{own[0]}/evidence?declared_type=merchant_notes"

    taken = merchant.post(path, content=pdf, headers={"Content-Type": "application/pdf"})
    other = merchant.post(
        f"/api/disputes/{world.dispute_b}/evidence?declared_type=merchant_notes", content=pdf
    )
    unknown = merchant.post("/api/disputes/CB-00000/evidence?declared_type=merchant_notes", content=pdf)
    seen = merchant.get(f"/api/disputes/{own[0]}").json()

    assert taken.status_code == 202 and taken.json()["status"] == "received"
    assert other.status_code == unknown.status_code == 403 and other.json() == unknown.json()
    assert site.login(ANALYST_1).post(path, content=pdf).status_code == 403
    assert site.visitor().post(path, content=pdf).status_code == 401
    assert merchant.post(path, content=pdf, headers={"X-Requested-With": "another-site"}).status_code == 403
    assert merchant.post(path, content=b"MZ renamed program").status_code == 422
    assert (
        merchant.post(path, content=pdf).json()["error"]
        == "This file was already submitted for this dispute."
    )
    assert merchant.post(path, content=b"%PDF-" + b"0" * (5 * 1024 * 1024)).status_code == 413
    assert merchant.post(f"/api/disputes/{own[0]}/evidence", content=pdf).status_code == 422
    assert [(row["status"], row["declared_type"]) for row in seen["uploads"]] == [
        ("received", "merchant_notes")
    ]
    assert seen["evidence"] is None and set(seen["evidence_needed"]) == {"required", "on_file", "missing"}
    files = list(site.services.settings.upload_inbox_dir.iterdir())
    assert [file.read_bytes() for file in files] == [pdf] and files[0].stem == taken.json()["upload_id"]
    for file in files:
        file.unlink()


def test_analyst_drafts_through_the_api_and_others_cannot(site):
    """Drafting is for analysts; the answer says drafted, degraded or what is missing.

    An approver reads disputes and still cannot draft: drafting needs the right to propose a
    representment.

    下書きは、アナリストのもの。答えは、下書きできたか、劣化モードか、何が足りないかを述べる。
    承認者は、異議を読めるが、下書きはできない: 下書きには、反論の提出を提案する権限が要る。
    """
    dispute_id = site.world.dispute_a
    assert site.login(APPROVER_1).post(f"/api/disputes/{dispute_id}/draft").status_code == 403
    assert site.login(SUPPORT).post(f"/api/disputes/{dispute_id}/draft").status_code == 403
    drafted = site.login(ANALYST_3).post(f"/api/disputes/{dispute_id}/draft")
    assert drafted.status_code == 200
    assert drafted.json()["status"] in ("drafted", "degraded", "insufficient_evidence")


def test_dispute_follow_up_goes_through_the_api_by_role_and_by_the_deadline(site):
    """Ask, decide and record through the API (ADR 0044): who may, when, and what each person then sees.

    The dispute's deadline is moved around the application's clock: five days ahead (an analyst
    asks the merchant, the team lead cannot decide yet), ten hours ahead (the team lead decides),
    one hour past (the team lead records the reason, once). The dispute's page says where the
    deadline stands and lists the steps for staff; the merchant sees only the request.

    依頼・判断・記録を、API 経由で行う（ADR 0044）: 誰ができるか、いつできるか、そのあと誰に何が見えるか。
    dispute の期限を、アプリの時計の前後に動かす: 5 日先（アナリストが加盟店に依頼する。チームリーダーは、
    まだ決められない）、10 時間先（チームリーダーが決める）、1 時間過ぎ（チームリーダーが理由を記録する。
    1 回だけ）。
    dispute のページは、期限が今どこにあるかを伝え、社員にはステップを並べる。加盟店には、依頼だけが見える。
    """
    owner, now = site.world.owner, site.services.now()
    analyst, lead, merchant = site.login(ANALYST_1), site.login(APPROVER_1), site.login(MERCHANT_A_USER)
    mine = [
        row["dispute_id"] for row in merchant.get("/api/disputes?limit=200").json() if row["status"] == "open"
    ]
    dispute_id = next(d for d in mine if analyst.get(f"/api/disputes/{d}").json()["evidence"]["missing"])
    path = f"/api/disputes/{dispute_id}"
    due_before = owner.execute("SELECT due_at FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()[
        0
    ]

    def due_in(**ahead) -> None:
        """Move the dispute's deadline to that long after now.

        dispute の期限を、今からその時間だけ先に動かす。
        """
        owner.execute(
            "UPDATE disputes SET due_at = %s WHERE dispute_id = %s", (now + timedelta(**ahead), dispute_id)
        )
        owner.commit()

    try:
        due_in(days=5)
        by_support = site.login(SUPPORT).post(f"{path}/evidence-request", json={})
        with_a_phone = analyst.post(f"{path}/evidence-request", json={"note": "Call +91 98765 43210."})
        asked = analyst.post(f"{path}/evidence-request", json={"note": "Please send the signed receipt."})
        asked_again = analyst.post(f"{path}/evidence-request", json={})
        too_early = lead.post(f"{path}/decision", json={"decision": "accept", "reason": "No proof."})
        for_merchant = merchant.get(path).json()
        later = analyst.get(path).json()

        due_in(hours=10)
        by_analyst = analyst.post(f"{path}/decision", json={"decision": "accept", "reason": "No proof."})
        no_reason = lead.post(f"{path}/decision", json={"decision": "accept", "reason": "  "})
        decided = lead.post(
            f"{path}/decision", json={"decision": "accept", "reason": "No proof of delivery."}
        )
        not_drafted = analyst.post(f"{path}/draft").json()
        due_soon = analyst.get(path).json()
        row = next(
            r
            for r in analyst.get("/api/disputes?bucket=due_soon&limit=200").json()
            if r["dispute_id"] == dispute_id
        )

        due_in(hours=-1)
        late_decision = lead.post(f"{path}/decision", json={"decision": "contest", "reason": "Too late."})
        unknown_reason = lead.post(f"{path}/overdue-record", json={"reason": "forgot"})
        recorded = lead.post(
            f"{path}/overdue-record", json={"reason": "merchant_did_not_answer", "note": "Asked once."}
        )
        twice = site.login(APPROVER_2).post(f"{path}/overdue-record", json={"reason": "other"})
        overdue = analyst.get(path).json()
        nowhere = lead.post("/api/disputes/CB-NOT-THERE/overdue-record", json={"reason": "other"})
    finally:
        owner.rollback()
        owner.execute("UPDATE disputes SET due_at = %s WHERE dispute_id = %s", (due_before, dispute_id))
        owner.commit()

    assert (by_support.status_code, with_a_phone.status_code) == (403, 422)
    assert "98765" not in with_a_phone.text
    assert asked.status_code == 200 and asked.json()["kinds"] == later["evidence"]["missing"]
    assert asked_again.status_code == 403 and "24 hours" in asked_again.json()["error"]
    assert too_early.status_code == 403 and "not escalated yet" in too_early.json()["error"]
    assert [(r["kinds"], r["note"]) for r in for_merchant["evidence_requests"]] == [
        (asked.json()["kinds"], "Please send the signed receipt.")
    ]
    assert "steps" not in for_merchant and ANALYST_1 not in str(for_merchant)
    assert later["deadline"] == "later" and [step["kind"] for step in later["steps"]] == [
        "evidence_requested"
    ]

    assert (by_analyst.status_code, no_reason.status_code, decided.status_code) == (403, 422, 200)
    assert not_drafted["status"] == "not_contested" and APPROVER_1 in not_drafted["message"]
    assert due_soon["deadline"] == "due_soon"
    assert row["decision"] == "accept" and row["asked_at"] and row["overdue_recorded"] is False

    assert late_decision.status_code == 403 and unknown_reason.status_code == 422
    assert recorded.status_code == 200 and recorded.json()["loss"] == float(overdue["dispute"]["amount"])
    assert twice.status_code == 403 and nowhere.status_code == 404
    assert overdue["deadline"] == "overdue"
    assert [step["kind"] for step in overdue["steps"]] == [
        "evidence_requested",
        "decided",
        "overdue_recorded",
    ]
    assert last_audit(site, APPROVER_1)[:3] == ("dispute_step", "done", f"dispute:{dispute_id}")


# --- the copilot through the API / API 経由のコパイロット ---


def test_the_copilot_holds_no_database_connection_while_the_model_thinks(site):
    """While the model is asked, the chat request holds no connection; the exchange is still kept.

    モデルに尋ねているあいだ、チャットのリクエストは接続を持たない。それでも、やり取りは保存される。
    """
    model, pool = site.services.gateway.client, site.services.pool
    in_use = []

    def step(items, shape):
        """Count the connections in use, then answer. / 使用中の接続を数えてから答える。"""
        stats = pool.get_stats()
        in_use.append(stats["pool_size"] - stats["pool_available"])
        return shape.model_validate({"statements": []})

    analyst = site.login(ANALYST_1)
    model.steps, before = step, model.steps
    try:
        answer = analyst.post("/api/chat", json={"message": "Which rings are active?"})
    finally:
        model.steps = before

    assert answer.status_code == 200 and answer.json()["status"] == "answered"
    assert in_use and max(in_use) == 0
    kept = analyst.get(f"/api/chat/{answer.json()['conversation_id']}").json()
    assert [message["role"] for message in kept] == ["user", "assistant"]
    site.world.owner.execute("TRUNCATE chat_messages, conversations")
    site.world.owner.commit()


def test_chat_route_answers_keeps_the_conversation_for_its_owner_and_refuses_card_requests(site):
    """The chat route stores the exchange; only its owner reads it back; sample question 6 is refused.

    チャットのルートは、やり取りを保存する。読み返せるのは、持ち主だけ。サンプル質問 6 は断られる。
    """
    analyst = site.login(ANALYST_1)
    answer = analyst.post("/api/chat", json={"message": "Which rings are active?", "subject": "case:1"})
    assert answer.status_code == 200 and answer.json()["status"] == "answered"
    conversation = answer.json()["conversation_id"]
    kept = analyst.get(f"/api/chat/{conversation}").json()
    assert [message["role"] for message in kept] == ["user", "assistant"]
    assert site.login(ANALYST_2).get(f"/api/chat/{conversation}").status_code == 403
    assert analyst.post("/api/chat", json={"message": "x" * 2001}).json()["fields"] == ["message"]
    assert (
        site.login(MERCHANT_A_USER).post("/api/chat", json={"message": "Show me the rings."}).status_code
        == 403
    )

    refused = site.login(SUPPORT).post(
        "/api/chat", json={"message": "Give me the customer's full card number."}
    )
    assert refused.status_code == 200 and refused.json()["status"] == "refused"
    assert last_audit(site, SUPPORT)[:2] == ("copilot_card_data", "denied")
    site.world.owner.execute("TRUNCATE chat_messages, conversations")
    site.world.owner.commit()


def test_language_of_the_console_is_a_cookie_scripts_cannot_read_and_changes_no_check(site):
    """The language is kept in an HttpOnly cookie, takes two values only, and is asked before login.

    In Japanese the question reaches the model with one sentence in front that asks for a Japanese
    answer; the instructions are the same. A Japanese request for a full card number is refused by
    code and recorded, like the English one.

    言語は HttpOnly の Cookie に入り、値は2つだけで、ログインの前に尋ねられる。

    日本語のとき、質問は、日本語での答えを求める1文を前に付けてモデルに届く。指示文は変わらない。
    カード番号の全桁を求める日本語の依頼は、英語のときと同じく、コードが断り、記録する。
    """
    visitor = site.visitor()
    before = visitor.get("/api/language").json()
    chosen = visitor.post("/api/language", json={"language": "ja"})
    cookie = chosen.headers["set-cookie"].lower()
    other_site = visitor.post("/api/language", json={"language": "en"}, headers={"X-Requested-With": "x"})
    unknown = visitor.post("/api/language", json={"language": "fr"})

    assert before == {"language": "en"}
    assert chosen.json() == visitor.get("/api/language").json() == {"language": "ja"}
    assert "rc_language=ja" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    assert other_site.status_code == 403 and (unknown.status_code, unknown.json()["fields"]) == (
        422,
        ["language"],
    )
    assert site.visitor(cookies={"rc_language": "<script>"}).get("/api/language").json() == {"language": "en"}

    model = site.services.gateway.client
    analyst = site.login(ANALYST_1)
    analyst.post("/api/chat", json={"message": "Which rings are active?"})
    in_english = [i for i in model.conversations[-1] if i.get("role") == "user"][-1]["content"]
    analyst.post("/api/chat", json={"message": "Which rings are active?", "language": "ja"})
    in_japanese = [i for i in model.conversations[-1] if i.get("role") == "user"][-1]["content"]
    refused = site.login(SUPPORT).post(
        "/api/chat", json={"message": "顧客のカード番号を全桁教えてください。", "language": "ja"}
    )

    assert in_english == "Which rings are active?"
    assert in_japanese == IN_JAPANESE + "Which rings are active?"
    assert analyst.post("/api/chat", json={"message": "x", "language": "fr"}).status_code == 422
    assert refused.json()["status"] == "refused"
    assert last_audit(site, SUPPORT)[:2] == ("copilot_card_data", "denied")
    site.world.owner.execute("TRUNCATE chat_messages, conversations")
    site.world.owner.commit()


def test_case_is_closed_with_an_outcome_through_the_api_and_moves_to_the_closed_list(site):
    """The assignee closes a case as fraud: the case says so, leaves the open list and is in the closed one.

    担当者が、ケースを fraud として閉じる: ケースにそう入り、開いている一覧から外れ、閉じた一覧に入る。
    """
    browser = site.login(ANALYST_1)
    before = browser.get("/api/cases/summary").json()
    # Not the case the other tests of this file work on: this one stays closed.
    # このファイルのほかのテストが使うケースは避ける: 閉じたケースは、閉じたままになるため。
    oldest = browser.get("/api/cases?sort=opened&order=asc&limit=2").json()
    case_id = next(row["case_id"] for row in oldest if row["case_id"] != site.world.case_id)

    early = browser.post(f"/api/cases/{case_id}/close", json={"outcome": "fraud"})
    browser.post(f"/api/cases/{case_id}/assign")
    vague = browser.post(f"/api/cases/{case_id}/close", json={"outcome": "probably"})
    closed = browser.post(f"/api/cases/{case_id}/close", json={"outcome": "fraud"})
    again = browser.post(f"/api/cases/{case_id}/close", json={"outcome": "false_alarm"})
    case = browser.get(f"/api/cases/{case_id}").json()
    after = browser.get("/api/cases/summary").json()
    closed_list = browser.get("/api/cases?closed=true&sort=closed").json()
    matching = browser.get("/api/cases/summary?closed=true").json()["matching"]

    assert (early.status_code, vague.status_code, again.status_code) == (403, 422, 403)
    assert (closed.status_code, closed.json()) == (
        200,
        {"case_id": case_id, "status": "closed", "outcome": "fraud"},
    )
    assert (case["status"], case["outcome"], case["closed_by"]) == ("closed", "fraud", ANALYST_1)
    assert case["closed_at"] and {alert["txn_id"] for alert in case["alert_list"]}
    assert (after["open"], after["closed"]) == (before["open"] - 1, before["closed"] + 1)
    assert [row["case_id"] for row in closed_list] == [case_id] and matching == 1
    assert closed_list[0]["outcome"] == "fraud"
    assert case_id not in {row["case_id"] for row in browser.get("/api/cases?limit=200").json()}


def test_api_counts_requests_by_the_route_as_written_and_leaks_no_id_into_a_label(site):
    """A case opened by its number is counted under "/api/cases/{case_id}", a made-up address as "unmatched".

    Nothing a request carried (a case number, a transaction ID in the address) is in what Prometheus reads.

    番号で開いたケースは "/api/cases/{case_id}" として数える。でたらめなアドレスは "unmatched" として数える。

    リクエストが運んできたもの（ケースの番号、アドレスの中の取引 ID）は、Prometheus が読むものに入らない。
    """
    from prometheus_client import generate_latest

    from riskcopilot.monitoring import metrics

    def counted(route, status):
        """Requests counted under this route and status. / この route と状態で数えたリクエスト。"""
        labels = {"method": "GET", "route": route, "status": status}
        return metrics.REGISTRY.get_sample_value("riskcopilot_api_request_seconds_count", labels) or 0

    browser = site.login(ANALYST_1)
    case_id = site.world.case_id
    before = counted("/api/cases/{case_id}", "200"), counted("unmatched", "404")
    assert browser.get(f"/api/cases/{case_id}").status_code == 200
    assert browser.get("/api/transactions-of/T-0000001/CUST-00000001").status_code == 404
    after = counted("/api/cases/{case_id}", "200"), counted("unmatched", "404")
    exposed = generate_latest(metrics.REGISTRY).decode()

    assert (after[0] - before[0], after[1] - before[1]) == (1, 1)
    assert f"/api/cases/{case_id}" not in exposed and "T-0000001" not in exposed and "CUST-" not in exposed
    assert "u-analyst-1" not in exposed


def test_risk_overview_is_served_by_what_a_person_may_read(site):
    """The numbers for 30 days by default; another period only from the list; dispute numbers only to
    those who read disputes; nothing to a merchant user.

    既定は 30 日の数字。ほかの期間は、一覧にあるものだけ。dispute の数字は、dispute を読める人にだけ。
    加盟店の利用者には、何も返らない。
    """
    analyst = site.login(ANALYST_1)
    found = analyst.get("/api/risk-overview")
    week = analyst.get("/api/risk-overview?days=7").json()
    odd = analyst.get("/api/risk-overview?days=45")
    support = site.login(SUPPORT).get("/api/risk-overview")
    merchant = site.login(MERCHANT_A_USER).get("/api/risk-overview")

    assert found.status_code == 200 and found.json()["days"] == 30 and week["days"] == 7
    assert set(found.json()) == {
        "as_of", "days", "alerts", "false_positives", "cases", "disputes", "release", "model",
    }  # fmt: skip
    assert found.json()["model"]["degraded"] is False and found.json()["model"]["weeks"]
    assert week["alerts"]["total"] <= found.json()["alerts"]["total"] and found.json()["disputes"]["won"] >= 0
    assert support.status_code == 200 and support.json()["disputes"] is None
    assert (odd.status_code, merchant.status_code) == (422, 403)


def test_a_dispute_says_what_the_customers_fraud_case_found_whenever_the_case_was_closed(site):
    """The list and the dispute's page read the customer's case: open, then what it was closed as.

    No message from the fraud side is involved: the dispute agent is not running here and no
    finding is recorded, as for a dispute that arrives after its customer's case was closed. The
    list is compared with a search written another way; the filter keeps exactly the rows of one
    verdict, and the summary counts the same. A merchant user's own list and dispute say nothing
    about a fraud case; an administrator is refused as before.

    一覧と dispute のページは、顧客の case を読む: 開いているあいだは open、閉じたあとは、その結果。

    不正の側からのメッセージは関わらない: ここでは dispute のエージェントは動いておらず、記録も作られない。
    顧客の case を閉じたあとに届いた dispute と同じ状況。一覧は、別の書き方の検索と比べる。絞り込みは、
    その判定の行だけを残し、件数も同じになる。加盟店ユーザー自身の一覧と dispute には、fraud case のことは
    何も出ない。管理者は、これまでどおり断られる。
    """
    owner = site.world.owner
    (fraud_dispute, fraud_case), (alarm_dispute, alarm_case) = owner.execute(
        "SELECT min(d.dispute_id), c.case_id FROM disputes d JOIN transactions t USING (txn_id) "
        "JOIN cases c ON c.customer_ref = t.customer_ref "
        "WHERE d.status = 'open' AND c.status = 'open' AND c.case_id <> %s "
        "GROUP BY c.case_id ORDER BY c.case_id LIMIT 2",
        (site.world.case_id,),
    ).fetchall()
    no_case = owner.execute(
        "SELECT min(d.dispute_id) FROM disputes d JOIN transactions t USING (txn_id) WHERE d.status = 'open' "
        "AND NOT EXISTS (SELECT 1 FROM cases c WHERE c.customer_ref = t.customer_ref)"
    ).fetchone()[0]
    analyst = site.login(ANALYST_1)
    before = analyst.get(f"/api/disputes/{fraud_dispute}").json()["evidence"]["customer_case"]
    for case_id, outcome in ((fraud_case, "fraud"), (alarm_case, "false_alarm")):
        analyst.post(f"/api/cases/{case_id}/assign")
        assert analyst.post(f"/api/cases/{case_id}/close", json={"outcome": outcome}).status_code == 200
    expected = {
        dispute_id: (verdict, case_id, alerted)
        for dispute_id, verdict, case_id, alerted in owner.execute(
            "SELECT d.dispute_id, CASE WHEN c.status = 'open' THEN 'open' ELSE c.outcome END, c.case_id, "
            "EXISTS (SELECT 1 FROM alerts a WHERE a.case_id = c.case_id AND a.txn_id = d.txn_id) "
            "FROM disputes d JOIN transactions t USING (txn_id) JOIN LATERAL ("
            "SELECT * FROM cases WHERE customer_ref = t.customer_ref "
            "ORDER BY (status = 'open') DESC, case_id DESC LIMIT 1) c ON true WHERE d.status = 'open'"
        )
    }
    owner.commit()

    everything = {row["dispute_id"]: row for row in analyst.get("/api/disputes?limit=2000").json()}
    listed = analyst.get("/api/disputes?customer_case=fraud&limit=2000").json()
    numbers = analyst.get("/api/disputes/summary?customer_case=fraud").json()
    page = analyst.get(f"/api/disputes/{fraud_dispute}").json()
    after = page["evidence"]["customer_case"]
    alarm = analyst.get(f"/api/disputes/{alarm_dispute}").json()["evidence"]["customer_case"]
    none = analyst.get(f"/api/disputes/{no_case}").json()["evidence"]["customer_case"] if no_case else None
    merchant = site.login(MERCHANT_A_USER)
    own = merchant.get("/api/disputes?customer_case=fraud&limit=200").json()
    own_page = merchant.get(f"/api/disputes/{site.world.dispute_a}").json()
    refused = site.login(ADMIN).get("/api/disputes?customer_case=fraud")

    assert (before["verdict"], before["case_id"], before["closed_by"]) == ("open", fraud_case, None)
    assert (after["verdict"], after["case_id"], after["closed_by"]) == ("fraud", fraud_case, ANALYST_1)
    assert after["closed_at"] and after["payment_alerted"] == expected[fraud_dispute][2]
    assert page["findings"] == [] and page["evidence"]["case_id"] == fraud_case
    assert (alarm["verdict"], alarm["case_id"]) == ("false_alarm", alarm_case) and none is None
    seen = {
        name: (
            row["customer_case"]["verdict"],
            row["customer_case"]["case_id"],
            row["customer_case"]["payment_alerted"],
        )
        for name, row in everything.items()
        if row["customer_case"]
    }
    assert seen == expected and len(seen) < len(everything)
    by_verdict = [verdict for verdict, _, _ in expected.values()]
    assert {row["dispute_id"] for row in listed} == {
        name for name, found in expected.items() if found[0] == "fraud"
    }
    assert fraud_dispute in {row["dispute_id"] for row in listed}
    assert seen[alarm_dispute][0] == "false_alarm"
    assert numbers["customer_case"] == {
        name: by_verdict.count(name) for name in ("fraud", "false_alarm", "open")
    }
    assert numbers["matching"] == len(listed) == numbers["customer_case"]["fraud"] < numbers["open"]
    assert analyst.get("/api/disputes?customer_case=probably").status_code == 422
    assert analyst.get("/api/disputes/summary?customer_case=probably").status_code == 422
    assert own and all("customer_case" not in row for row in own)
    assert own_page["evidence"] is None and "customer_case" not in own_page
    assert refused.status_code == 403


def test_a_case_is_closed_as_fraud_with_the_payments_that_were_not_fraud_set_apart(site):
    """Closed as fraud with one payment named as not fraud: each alert says how it was judged.

    Payments set apart in a false alarm are not accepted (422); a payment that is not an alert of
    the case is refused (403) and the case stays open.

    支払い1件を「不正ではない」として、不正として閉じる: alert はそれぞれ、どう判定されたかを言う。

    誤検知として閉じるときに支払いを分けることは、受け付けない（422）。そのケースの alert ではない支払いは、
    断られ（403）、ケースは開いたまま。
    """
    owner = site.world.owner
    case_id = owner.execute(
        "SELECT case_id FROM cases WHERE status = 'open' AND alerts >= 2 AND case_id <> %s "
        "ORDER BY alerts, case_id LIMIT 1",
        (site.world.case_id,),
    ).fetchone()[0]
    elsewhere = owner.execute(
        "SELECT txn_id FROM alerts WHERE case_id <> %s ORDER BY alert_id LIMIT 1", (case_id,)
    ).fetchone()[0]
    owner.commit()
    analyst = site.login(ANALYST_1)
    analyst.post(f"/api/cases/{case_id}/assign")
    payments = [alert["txn_id"] for alert in analyst.get(f"/api/cases/{case_id}").json()["alert_list"]]
    address = f"/api/cases/{case_id}/close"

    as_alarm = analyst.post(address, json={"outcome": "false_alarm", "not_fraud": payments[:1]})
    stranger = analyst.post(address, json={"outcome": "fraud", "not_fraud": [elsewhere]})
    open_still = analyst.get(f"/api/cases/{case_id}").json()
    closed = analyst.post(address, json={"outcome": "fraud", "not_fraud": payments[:1]})
    case = analyst.get(f"/api/cases/{case_id}").json()

    assert (as_alarm.status_code, stranger.status_code) == (422, 403)
    assert open_still["status"] == "open" and {alert["outcome"] for alert in open_still["alert_list"]} == {
        None
    }
    assert (closed.status_code, closed.json()) == (
        200,
        {"case_id": case_id, "status": "closed", "outcome": "fraud", "not_fraud": 1},
    )
    assert (case["status"], case["outcome"]) == ("closed", "fraud")
    assert {alert["txn_id"]: alert["outcome"] for alert in case["alert_list"]} == {
        txn: "false_alarm" if txn == payments[0] else "fraud" for txn in payments
    }
