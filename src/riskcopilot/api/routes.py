"""The routes of the API. Each one does three things and nothing else:

    1. find out who is asking (the session cookie), 2. take the input in a checked shape,
    3. call a function of the application "as" that person, and commit.

No route decides what a person may do. That is decided inside the functions they call, from the
person's roles, at every call (`Access`), and by the database for privileged actions.

API のルート。どのルートも、3つのことだけをする:

    1. 誰が頼んでいるかを調べる（セッションの Cookie）、2. 入力を、検査済みの形で受け取る、
    3. アプリの関数を「その人として」呼び、確定する。

その人に何ができるかを、ルートは決めない。決めるのは、ルートが呼ぶ関数の中で、呼び出しのたびに、その人の役割から
（`Access`）。特権操作については、データベース。
"""

from collections.abc import Iterator
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Path, Query, Request, Response

from riskcopilot import tracing
from riskcopilot.access import (
    case_files,
    dispute_steps,
    notes,
    sessions,
    source_files,
    unmask,
    uploads,
    users,
    views,
)  # fmt: skip
from riskcopilot.access.roles import READ_AUDIT_LOG, permissions_of
from riskcopilot.api.schemas import (
    ActionType,
    ChatIn,
    CloseIn,
    DecideIn,
    DisputeDecisionIn,
    EvidenceRequestIn,
    LanguageIn,
    LoginIn,
    NoteIn,
    OverdueIn,
    ProposeIn,
    ReverseIn,
    RoleIn,
    UnmaskIn,
)
from riskcopilot.api.services import Services
from riskcopilot.copilot import memory
from riskcopilot.copilot.chat import PROMPT_VERSION
from riskcopilot.db.lent import LentConnection
from riskcopilot.monitoring import overview as risk_numbers
from riskcopilot.scoring.scorer import REASONS

COOKIE = "rc_session"
LANGUAGE_COOKIE = "rc_language"
LANGUAGES = ("en", "ja")
YEAR = 365 * 24 * 3600
CONSOLE_HEADER = "riskcopilot-console"
WATCHING = "numbers"
router = APIRouter(prefix="/api")


def services_of(request: Request) -> Services:
    """The shared services of this application. / このアプリの共有の部品。"""
    return request.app.state.services


def database(services: Annotated[Services, Depends(services_of)]) -> Iterator[psycopg.Connection]:
    """A connection for one request: committed when the request ends well, rolled back otherwise.

    リクエスト1件のための接続: リクエストが正常に終われば確定し、そうでなければ取り消す。
    """
    with services.pool.connection() as connection:
        yield connection


def from_console(x_requested_with: Annotated[str | None, Header()] = None) -> None:
    """Refuse a request that changes something unless our own page sent it.

    A browser adds this header only when a script of the same site asks it to, so a form on
    another site cannot make a logged-in person's browser send such a request (CSRF).

    何かを変えるリクエストは、私たちのページが送ったものでなければ断る。
    ブラウザがこのヘッダーを付けるのは、同じサイトのスクリプトが頼んだときだけ。だから、ほかのサイトのフォームが、
    ログイン中の人のブラウザに、こういうリクエストを送らせることはできない（CSRF）。
    """
    if x_requested_with != CONSOLE_HEADER:
        raise HTTPException(status_code=403, detail="This request did not come from the console.")


def user(
    connection: Annotated[psycopg.Connection, Depends(database)],
    rc_session: Annotated[str | None, Cookie()] = None,
    x_console_watch: Annotated[str | None, Header()] = None,
) -> str:
    """The ID of the person who is logged in, or the answer 401.

    A request the page sends by itself to keep its numbers current says so in a header. Such a
    request is answered like any other but does not count as the person being there, so the
    session of an unattended page still ends. Leaving the header out can only keep one's own
    session alive, which every request of a person does anyway.

    ログインしている人の ID。ログインしていなければ、401 を返す。

    ページが、数字を新しく保つために自分で送るリクエストは、ヘッダーでそう名乗る。答えはほかと同じだが、
    本人がそこにいる、とは数えない。だから、誰も見ていないページのセッションも、終わる。
    ヘッダーを付けなくても、自分のセッションが続くだけで、それは人のリクエストがいつもしていること。
    """
    user_id = sessions.user_of(connection, rc_session, by_person=x_console_watch != WATCHING)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Log in first.")
    tracing.annotate(user__id=user_id)
    return user_id


Db = Annotated[psycopg.Connection, Depends(database)]
User = Annotated[str, Depends(user)]


def user_briefly(
    services: Annotated[Services, Depends(services_of)],
    rc_session: Annotated[str | None, Cookie()] = None,
    x_console_watch: Annotated[str | None, Header()] = None,
) -> str:
    """The person who is logged in, checked on a connection that is given back at once.

    For a request that waits long for something else (the copilot waits for the model), so that it
    does not hold a connection for the whole request as `user` does.

    ログインしている人。確かめた接続は、すぐに返す。
    ほかのものを長く待つリクエスト（コパイロットはモデルを待つ）のため。`user` のように、リクエストの
    あいだずっと接続を握らないようにする。
    """
    with services.pool.connection() as connection:
        return user(connection, rc_session, x_console_watch)


BrieflyChecked = Annotated[str, Depends(user_briefly)]


async def file_body(request: Request, user_id: User) -> bytes | None:
    """The body of an upload, read up to the limit. Out: the bytes, or None when it is larger.

    A body that announces more than the limit is not read at all, and one that turns out larger
    is dropped where it crosses the limit, so a large upload cannot fill the memory. Only a
    logged-in person gets this far (`user_id` is here for that order, not for its value).

    アップロードの本体を、上限まで読む。出力: バイト列。上限より大きければ None。
    上限より大きいと名乗る本体は、まったく読まない。読んでみて大きかった本体は、上限を超えたところで捨てる。
    大きなアップロードで、メモリを埋められないようにするため。ここまで来るのは、ログインしている人だけ
    （`user_id` は、その順番のためにあり、値は使わない）。
    """
    announced = request.headers.get("content-length", "")
    if announced.isdigit() and int(announced) > uploads.MAX_BYTES:
        return None
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > uploads.MAX_BYTES:
            return None
    return bytes(received)


FileBody = Annotated[bytes | None, Depends(file_body)]
Shared = Annotated[Services, Depends(services_of)]
Changing = Depends(from_console)
# An ID in a path: of a person, of a transaction. / パスの中の ID: 利用者の、取引の。
PathId = Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_:.\-]+$")]

# --- session / セッション ---


@router.post("/login", dependencies=[Changing])
def login(body: LoginIn, response: Response, services: Shared) -> dict:
    """Check the password and set the session cookie.

    パスワードを確かめ、セッションの Cookie を設定する。
    """
    token = sessions.login(services.conninfo, body.user_id, body.password)
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(sessions.SESSION_MAX.total_seconds()),
        httponly=True,
        samesite="strict",
        secure=services.settings.app_env not in ("local", "ci"),
        path="/",
    )
    return {"user_id": body.user_id}


@router.post("/logout", dependencies=[Changing])
def logout(response: Response, connection: Db, rc_session: Annotated[str | None, Cookie()] = None) -> dict:
    """End the session and remove the cookie. / セッションを終わらせ、Cookie を消す。"""
    sessions.logout(connection, rc_session)
    connection.commit()
    response.delete_cookie(COOKIE, path="/")
    return {}


@router.get("/language")
def language(rc_language: Annotated[str | None, Cookie()] = None) -> dict:
    """The language this browser chose for the console; English when none was chosen.

    It is asked before login, so that the login form already speaks the language. It says
    nothing about a person: the cookie holds one of two fixed words.

    このブラウザがコンソールに選んだ言語。選んでいなければ、英語。
    ログインの前に尋ねる。ログインのフォームから、その言語で出すため。人については何も言わない:
    Cookie に入るのは、決まった2つの語のどちらかだけ。
    """
    return {"language": rc_language if rc_language in LANGUAGES else "en"}


@router.post("/language", dependencies=[Changing])
def choose_language(body: LanguageIn, response: Response, services: Shared) -> dict:
    """Remember the language of the console in a cookie of this browser.

    Only the words on screen change. The records, search and the checks stay as they are.

    コンソールの言語を、このブラウザの Cookie に覚える。
    変わるのは、画面の言葉だけ。記録も、検索も、検査も、そのまま。
    """
    response.set_cookie(
        LANGUAGE_COOKIE,
        body.language,
        max_age=YEAR,
        httponly=True,
        samesite="strict",
        secure=services.settings.app_env not in ("local", "ci"),
        path="/",
    )
    return {"language": body.language}


@router.get("/me")
def me(user_id: User, connection: Db, services: Shared) -> dict:
    """Who is logged in, and what their roles allow at this moment (the console shows screens by it).

    誰がログインしているかと、いまの時点でその役割が許していること（コンソールが、正しい画面を出すために使う）。
    """
    actor = services.access.actor(connection, user_id)
    name = connection.execute("SELECT display_name FROM users WHERE user_id = %s", (user_id,)).fetchone()[0]
    return {
        "user_id": user_id,
        "display_name": name,
        "roles": sorted(actor.roles),
        "permissions": sorted(permissions_of(actor.roles)),
        "merchant_id": actor.merchant_id,
    }


@router.get("/overview")
def overview(user_id: User, connection: Db, services: Shared) -> dict:
    """The numbers next to the console's menu, as far as this person may see them.

    コンソールのメニューの横に出す数字。その人に見える範囲で。
    """
    return views.overview(connection, services.access, user_id, services.now())


@router.get("/risk-overview")
def risk_overview(user_id: User, connection: Db, services: Shared, days: int = 30) -> dict:
    """The risk numbers of the last 7, 30 or 90 days: alerts, false positives, cases, disputes, the release.

    直近 7・30・90 日のリスクの数字: alert、false positive、ケース、dispute、リリース。
    """
    if days not in risk_numbers.PERIODS:
        raise HTTPException(status_code=422, detail=f"days must be one of {list(risk_numbers.PERIODS)}")
    return risk_numbers.risk_overview(connection, services.access, user_id, services.now(), days)


@router.get("/reference")
def reference(user_id: User) -> dict:
    """What the codes on screen mean, in words: the reasons behind a risk score.

    画面に出るコードの意味を、言葉で: リスクスコアの理由。
    """
    return {"reasons": REASONS}


# --- cases and rings / ケースと不正グループ ---


CaseSort = Literal["score", "alerts", "amount", "last_alert", "opened", "closed"]


@router.get("/cases")
def cases(
    user_id: User,
    connection: Db,
    services: Shared,
    mine: bool = False,
    in_ring: bool = False,
    unassigned: bool = False,
    high: bool = False,
    closed: bool = False,
    sort: CaseSort = "score",
    order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict]:
    """The open cases, sorted and filtered as asked; with `closed`, the closed ones.

    開いているケース。頼まれたとおりに並べ、絞り込む。`closed` を付けると、閉じたケース。
    """
    return views.list_cases(
        connection, services.access, user_id, limit, mine, sort=sort, descending=order == "desc",
        in_ring=in_ring, unassigned=unassigned, high=high, offset=offset, closed=closed,
    )  # fmt: skip


@router.get("/cases/summary")
def cases_summary(
    user_id: User,
    connection: Db,
    services: Shared,
    mine: bool = False,
    in_ring: bool = False,
    unassigned: bool = False,
    high: bool = False,
    closed: bool = False,
) -> dict:
    """How many open cases there are, by kind and matching the filters; and how many are closed.

    開いているケースの件数。種類ごとと、絞り込みに合うもの。閉じたケースの件数も返す。
    """
    return views.case_summary(
        connection, services.access, user_id, mine=mine, in_ring=in_ring, unassigned=unassigned, high=high,
        closed=closed,
    )  # fmt: skip


@router.get("/cases/{case_id}")
def case(case_id: int, user_id: User, connection: Db, services: Shared) -> dict:
    """One case. / ケース1件。"""
    return views.get_case(connection, services.access, user_id, case_id)


@router.post("/cases/{case_id}/assign", dependencies=[Changing])
def take_case(case_id: int, user_id: User, connection: Db, services: Shared) -> dict:
    """Take a case oneself. / ケースを、自分の担当にする。"""
    notes.assign_case(connection, services.access, user_id, case_id)
    connection.commit()
    return {"case_id": case_id, "assigned_to": user_id}


@router.post("/cases/{case_id}/close", dependencies=[Changing])
def close_case(case_id: int, body: CloseIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Close a case as fraud or as a false alarm; only the person it is assigned to can.

    Closed as fraud, `not_fraud` names the alerts (by transaction ID) that were not fraud.

    ケースを、fraud か false alarm として閉じる。閉じられるのは、担当者だけ。

    fraud として閉じるとき、`not_fraud` で、不正ではなかった alert（取引 ID）を指定できる。
    """
    if body.not_fraud and body.outcome != "fraud":
        raise HTTPException(status_code=422, detail="not_fraud is given only with the outcome fraud")
    apart = sorted(set(body.not_fraud))
    notes.close_case(connection, services.access, user_id, case_id, body.outcome, services.now(), apart)
    connection.commit()
    closed = {"case_id": case_id, "status": "closed", "outcome": body.outcome}
    return closed | ({"not_fraud": len(apart)} if apart else {})


@router.post("/cases/{case_id}/notes", status_code=201, dependencies=[Changing])
def add_note(case_id: int, body: NoteIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Add an investigation note; a note with a name or another clear value is refused.

    調査メモを足す。氏名や、そのほかの平文の値を含むメモは、断る。
    """
    note_id = notes.add_note(connection, services.access, user_id, case_id, body.body, services.names)
    connection.commit()
    return {"note_id": note_id}


@router.post("/cases/{case_id}/files", status_code=202, dependencies=[Changing])
def attach_file(
    case_id: int,
    body: FileBody,
    user_id: User,
    connection: Db,
    services: Shared,
    kind: Annotated[str, Query(max_length=40)],
) -> dict:
    """Attach a file to a case. The body is the file; it is taken unopened and read by the intake.

    Only the protected text of the file is ever shown; the file itself is deleted once read.

    ケースにファイルを付ける。本体が、ファイルそのもの。開かずに受け取り、取り込みの処理が読む。
    見せるのは、ファイルの保護した文章だけ。ファイルそのものは、読んだら消す。
    """
    with tracing.span("case_file.attach", case__id=case_id):
        if body is None:
            case_files.refuse_too_large(connection, services.access, user_id, case_id)
        taken = case_files.attach(
            connection, services.access, user_id, case_id, kind, body, services.settings.upload_inbox_dir
        )
    connection.commit()
    return taken


@router.get("/rings")
def rings(user_id: User, connection: Db, services: Shared) -> list[dict]:
    """The fraud rings with their summaries. / 不正グループと、その要約。"""
    return views.list_rings(connection, services.access, user_id)


@router.get("/rings/{ring_id}")
def ring(ring_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """One ring with its graph. / 不正グループ1つと、そのグラフ。"""
    return views.get_ring(connection, services.access, user_id, ring_id)


# --- disputes and merchants / 異議と加盟店 ---


DisputeSort = Literal["urgency", "due", "amount", "merchant"]
DisputeBucket = Literal["overdue", "due_soon", "later"]
CaseVerdict = Literal["fraud", "false_alarm", "open"]


@router.get("/disputes")
def disputes(
    user_id: User,
    connection: Db,
    services: Shared,
    at_risk: bool = False,
    incomplete: bool = False,
    complete: bool = False,
    written: bool = False,
    customer_case: CaseVerdict | None = None,
    bucket: DisputeBucket | None = None,
    sort: DisputeSort = "urgency",
    order: Literal["asc", "desc"] = "asc",
    limit: Annotated[int, Query(ge=1, le=2000)] = 200,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict]:
    """The dispute queue, sorted and filtered as asked.

    With `at_risk`, what is overdue or due within 48 hours; with `written`, what a customer wrote about;
    with `complete`, those whose required evidence is all on file; with `customer_case`, those
    whose customer's fraud case found that ("fraud", "false_alarm" or "open").

    異議のキュー。頼まれたとおりに並べ、絞り込む。
    `at_risk` を付けると、期限切れか、48 時間以内に期限が来るもの。
    `written` を付けると、顧客が書いてきたもの。`complete` を付けると、必要な証拠がそろっているもの。
    `customer_case` を付けると、顧客の fraud case の判定がそれであるもの。
    """
    found = views.dispute_queue(
        connection, services.access, user_id, services.now(), at_risk, sort=sort,
        descending=order == "desc", bucket=bucket, incomplete=incomplete, written=written, complete=complete,
        case=customer_case,
    )  # fmt: skip
    return found[offset : offset + limit]


@router.get("/disputes/summary")
def disputes_summary(
    user_id: User,
    connection: Db,
    services: Shared,
    incomplete: bool = False,
    complete: bool = False,
    written: bool = False,
    customer_case: CaseVerdict | None = None,
    bucket: DisputeBucket | None = None,
) -> dict:
    """How many open disputes there are, by deadline and matching the filters.

    開いている異議の件数。期限の区分ごとと、絞り込みに合うもの。
    """
    return views.dispute_summary(
        connection, services.access, user_id, services.now(), bucket=bucket, incomplete=incomplete,
        written=written, complete=complete, case=customer_case,
    )  # fmt: skip


@router.get("/disputes/{dispute_id}")
def dispute(dispute_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """One dispute with its evidence pack and latest draft. / 異議1件と、証拠の一式、最新の下書き。"""
    return views.get_dispute(connection, services.access, user_id, dispute_id, services.now())


@router.post("/disputes/{dispute_id}/evidence", status_code=202, dependencies=[Changing])
def submit_evidence(
    dispute_id: str,
    body: FileBody,
    user_id: User,
    connection: Db,
    services: Shared,
    declared_type: Annotated[str, Query(max_length=40)],
) -> dict:
    """Take a file of evidence for a dispute of the person's own merchant. The body is the file.

    The answer is 202: the file is in the inbox, and the intake will read it. Its name and the
    content type the browser sends are not used; what the file is, is read from its content.

    その人の加盟店の異議に、証拠のファイルを受け取る。本体が、ファイルそのもの。
    答えは 202: ファイルは受け取り箱にあり、取り込みの処理がこれから読む。ファイルの名前と、ブラウザが送る
    種類は使わない。ファイルが何であるかは、中身から読む。
    """
    with tracing.span("evidence.submit", dispute__id=dispute_id):
        if body is None:
            uploads.refuse_too_large(connection, services.access, user_id, dispute_id)
        taken = uploads.submit(
            connection, services.access, user_id, dispute_id, declared_type, body,
            services.settings.upload_inbox_dir,
        )  # fmt: skip
    connection.commit()
    return taken


@router.post("/disputes/{dispute_id}/evidence-request", dependencies=[Changing])
def ask_for_evidence(
    dispute_id: str, body: EvidenceRequestIn, user_id: User, connection: Db, services: Shared
) -> dict:
    """An analyst asks the merchant for the documents the dispute still lacks; the request is recorded.

    Which documents are missing is worked out by the server, not sent by the page.

    アナリストが、dispute にまだ足りない文書を加盟店に依頼する。依頼は記録される。
    どの文書が足りないかは、サーバーが求める。ページからは送らない。
    """
    asked = dispute_steps.request_evidence(
        connection, services.access, user_id, dispute_id, body.note, services.now()
    )
    connection.commit()
    return asked


@router.post("/disputes/{dispute_id}/decision", dependencies=[Changing])
def decide_dispute(
    dispute_id: str, body: DisputeDecisionIn, user_id: User, connection: Db, services: Shared
) -> dict:
    """The team lead (an approver) accepts or contests a dispute with 48 hours or less left.

    チームリーダー（承認者）が、期限まで 48 時間以内の dispute を、受け入れるか、反論するかを決める。
    """
    decided = dispute_steps.decide(
        connection, services.access, user_id, dispute_id, body.decision, body.reason, services.now()
    )
    connection.commit()
    return decided


@router.post("/disputes/{dispute_id}/overdue-record", dependencies=[Changing])
def record_missed_deadline(
    dispute_id: str, body: OverdueIn, user_id: User, connection: Db, services: Shared
) -> dict:
    """The team lead (an approver) records why a deadline was missed; the loss is the dispute's amount.

    チームリーダー（承認者）が、期限を過ぎた理由を記録する。損失は、dispute の金額。
    """
    kept = dispute_steps.record_overdue(
        connection, services.access, user_id, dispute_id, body.reason, body.note, services.now()
    )
    connection.commit()
    return kept


@router.post("/disputes/{dispute_id}/draft", dependencies=[Changing])
def draft(dispute_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """Draft the representment of a dispute. / 異議の反論を下書きする。"""
    result = views.draft_dispute(
        connection, services.access, user_id, dispute_id, services.llm, services.search
    )
    connection.commit()
    return result


@router.get("/merchants/{merchant_id}")
def merchant(merchant_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """The profile of a merchant with the refund analysis. / 加盟店のプロフィールと、返金の分析。"""
    return views.merchant_profile(connection, services.access, user_id, merchant_id, services.now())


# --- privileged actions / 特権操作 ---

IdempotencyKey = Annotated[str | None, Header(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_\-]+$")]


ActionStatus = Literal["proposed", "approved", "executed", "verified", "rejected", "reversed"]


@router.get("/actions")
def actions(
    user_id: User,
    connection: Db,
    services: Shared,
    waiting: bool = False,
    status: ActionStatus | None = None,
    action_type: ActionType | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict]:
    """The latest actions, by status or type if asked; with `waiting`, the approval queue of this approver.

    最近の操作。頼まれれば、状態や種類で絞る。`waiting` を付けると、この承認者の承認キュー。
    """
    if waiting:
        return services.workflow.waiting_for(connection, user_id)
    return services.workflow.recent(connection, user_id, limit, status=status, action_type=action_type)


def _step(
    services: Services, connection: psycopg.Connection, user_id: str, action_id: str, step: str, comment=""
):
    """One step of an action (approve, reject, execute) inside a span that names the action and the step.

    The ID of the action is on the span of every step, so the proposal, the approvals and the
    execution of one action can be found together although different people made them.

    操作の手順1つ（承認、却下、実行）を、操作と手順の名前が入ったスパンの中で行う。
    どの手順のスパンにも操作の ID が入るので、別々の人が行った提案・承認・実行を、まとめて探せる。
    """
    with tracing.span("action.step", action__id=action_id, action__step=step) as traced:
        if step == "execute":
            after = services.workflow.execute(connection, user_id, action_id)
        else:
            after = services.workflow.decide(connection, user_id, action_id, step == "approve", comment)
        traced.set(action__type=after["action_type"], action__status=after["status"])
        return after


@router.get("/actions/{action_id}")
def action(action_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """One action with the decisions on it. / 操作1件と、それへの判断。"""
    return services.workflow.get(connection, user_id, action_id)


@router.post("/actions", status_code=201, dependencies=[Changing])
def propose(
    body: ProposeIn, user_id: User, connection: Db, services: Shared, idempotency_key: IdempotencyKey = None
) -> dict:
    """Propose a privileged action. Sending the same Idempotency-Key again returns the first proposal.

    特権操作を提案する。同じ Idempotency-Key をもう一度送ると、最初の提案が返る。
    """
    with tracing.span(
        "action.propose", action__type=body.action_type, action__step="propose", case__id=body.case_id
    ) as traced:
        proposed = services.workflow.propose(
            connection, user_id, body.action_type, body.target, body.reason, now=services.now(),
            amount=body.amount, days=body.days, evidence=body.evidence, case_id=body.case_id,
            idempotency_key=idempotency_key,
        )  # fmt: skip
        traced.set(action__id=str(proposed["action_id"]), action__status=proposed["status"])
    connection.commit()
    return proposed


@router.post("/actions/{action_id}/approve", dependencies=[Changing])
def approve(action_id: str, body: DecideIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Approve a proposed action. / 提案された操作を承認する。"""
    decided = _step(services, connection, user_id, action_id, "approve", body.comment)
    connection.commit()
    return decided


@router.post("/actions/{action_id}/reject", dependencies=[Changing])
def reject(action_id: str, body: DecideIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Reject a proposed action. / 提案された操作を却下する。"""
    decided = _step(services, connection, user_id, action_id, "reject", body.comment)
    connection.commit()
    return decided


@router.post("/actions/{action_id}/run", dependencies=[Changing])
def run(action_id: str, user_id: User, connection: Db, services: Shared) -> dict:
    """Execute an approved action in the simulator and verify the result.

    承認済みの操作を、シミュレーターで実行し、結果を確認する。
    """
    done = _step(services, connection, user_id, action_id, "execute")
    connection.commit()
    return done


@router.post("/actions/{action_id}/reverse", status_code=201, dependencies=[Changing])
def reverse(
    action_id: str,
    body: ReverseIn,
    user_id: User,
    connection: Db,
    services: Shared,
    idempotency_key: IdempotencyKey = None,
) -> dict:
    """Propose to take back an executed action. / 実行済みの操作を元に戻すことを提案する。"""
    reversal = services.workflow.propose_reversal(
        connection, user_id, action_id, body.reason, idempotency_key=idempotency_key
    )
    connection.commit()
    return reversal


# --- copilot / コパイロット ---


@router.post("/chat", dependencies=[Changing])
def chat(body: ChatIn, user_id: BrieflyChecked, services: Shared) -> dict:
    """Ask the copilot. It answers from the records as this person, and can change nothing.

    The connection is borrowed only while records are read and written, and given back while the
    model is waited for (`LentConnection`), so 300 people at once do not wait for connections.

    コパイロットに尋ねる。この人として、記録から答える。コパイロットは、何も変えられない。
    接続は、記録を読み書きするあいだだけ借り、モデルを待つあいだは返す（`LentConnection`）。
    だから、同時に 300 人いても、接続を待たない。
    """
    connection = LentConnection(services.pool)
    try:
        reply = _answer(body, user_id, connection, services)
    except BaseException:
        connection.give_back(ok=False)
        raise
    connection.give_back()
    return services.copilot.as_dict(reply)


def _answer(body: ChatIn, user_id: str, connection: LentConnection, services: Services):
    """The copilot's reply, traced. / コパイロットの答え。トレースを付ける。"""
    with tracing.span("copilot.answer", prompt__version=PROMPT_VERSION) as traced:
        reply = services.copilot.answer(
            connection, user_id, body.message, now=services.now(), conversation_id=body.conversation_id,
            subject=body.subject, language=body.language,
        )  # fmt: skip
        traced.set(
            copilot__status=reply.status, copilot__rounds=len(reply.tools),
            copilot__statements_kept=len(reply.statements), copilot__statements_dropped=len(reply.dropped),
            copilot__has_draft=reply.draft is not None, copilot__has_proposal=reply.proposal is not None,
        )  # fmt: skip
    return reply


@router.get("/chat/{conversation_id}")
def conversation(conversation_id: str, user_id: User, connection: Db, services: Shared) -> list[dict]:
    """The messages of one's own conversation, oldest first. / 自分の会話のメッセージ。古い順。"""
    return memory.history(connection, services.access, user_id, conversation_id)


# --- transactions / 取引 ---

Band = Literal["none", "review", "high"]
Found = Annotated[str | None, Query(max_length=64, pattern=r"^[A-Za-z0-9_:.\-]+$")]


@router.get("/transactions")
def transactions(
    user_id: User,
    connection: Db,
    services: Shared,
    band: Band | None = None,
    find: Found = None,
    sort: Literal["occurred", "score", "amount"] = "occurred",
    order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict]:
    """Every scored transaction, also those below the alert threshold, sorted and narrowed as asked.

    スコアの付いた取引すべて。アラートのしきい値より下のものも含む。頼まれたとおりに並べ、絞り込む。
    """
    return views.list_transactions(
        connection, services.access, user_id, band=band, find=find, sort=sort, descending=order == "desc",
        limit=limit, offset=offset,
    )  # fmt: skip


@router.get("/transactions/summary")
def transactions_summary(
    user_id: User, connection: Db, services: Shared, band: Band | None = None, find: Found = None
) -> dict:
    """How many transactions were scored, by band and matching the filters, with the thresholds in force.

    スコアの付いた取引の件数。band ごとと、絞り込みに合うもの。いま効いているしきい値も返す。
    """
    model = services.scorer_model
    return views.transaction_summary(
        connection,
        services.access,
        user_id,
        model.review_threshold,
        model.high_threshold,
        band=band,
        find=find,
    )


@router.get("/transactions/{txn_id}")
def transaction(txn_id: PathId, user_id: User, connection: Db, services: Shared) -> dict:
    """One transaction with its risk score, reasons, alert, case and disputes.

    取引1件と、そのリスクスコア、理由、アラート、ケース、異議。
    """
    return views.transaction_detail(connection, services.access, user_id, txn_id)


# --- unmask and audit / マスクの解除と監査ログ ---


@router.post("/unmask", dependencies=[Changing])
def reveal(body: UnmaskIn, user_id: User, services: Shared) -> dict:
    """Show the clear value behind a token to an entitled person. Only the console has this route.

    The decision and its audit row are made by the database (see `access.unmask`). The value is
    returned once, with the moment until which the console may keep it on screen.

    権限のある人に、トークンの裏の平文の値を見せる。このルートは、コンソールのもの。コパイロットには、これに当たる道具がない。
    判断と、その監査ログの行は、データベースが作る（`access.unmask` を参照）。値は1回だけ返し、
    コンソールが画面に出しておいてよい期限を付ける。
    """
    shown = unmask.unmask(
        services.conninfo, services.vault_key, user_id, body.token, body.reason, body.case_id
    )
    return {"token": shown.token, "value": shown.value, "expires_at": shown.expires_at}


@router.get("/audit")
def audit_log(
    user_id: User,
    connection: Db,
    services: Shared,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    outcome: Literal["done", "denied", "failed"] | None = None,
) -> list[dict]:
    """The latest audit rows, newest first, for compliance.

    最新の監査ログの行。新しい順。コンプライアンス向け。
    """
    services.access.require(connection, user_id, READ_AUDIT_LOG, "audit_log")
    rows = connection.execute(
        "SELECT entry_id, occurred_at, actor, action, outcome, resource, amount, reason, detail "
        "FROM audit_log WHERE (%s::text IS NULL OR outcome = %s) ORDER BY entry_id DESC LIMIT %s",
        (outcome, outcome, limit),
    ).fetchall()
    names = (
        "entry_id",
        "occurred_at",
        "actor",
        "action",
        "outcome",
        "resource",
        "amount",
        "reason",
        "detail",
    )
    return [dict(zip(names, row, strict=True)) for row in rows]


# --- users and roles / 利用者と役割 ---


@router.post("/source-files", status_code=202, dependencies=[Changing])
def hand_over_source_file(
    body: FileBody,
    user_id: User,
    connection: Db,
    services: Shared,
    name: Annotated[str, Query(min_length=1, max_length=200)],
) -> dict:
    """Hand over a source file (transactions, chargebacks, ...). Taken unopened; the intake reads it.

    ソースのファイル（取引、チャージバックなど）を渡す。開かずに受け取り、intake が読む。
    """
    with tracing.span("source_file.submit"):
        if body is None:
            source_files.refuse_too_large(connection, services.access, user_id, name)
        taken = source_files.submit(
            connection, services.access, user_id, name, body, services.settings.upload_inbox_dir
        )
    connection.commit()
    return taken


@router.get("/source-files")
def source_file_list(user_id: User, connection: Db, services: Shared) -> dict:
    """The latest source files and what happened to each. Administrators only.

    最近のソースのファイルと、それぞれに起きたこと。管理者だけ。
    """
    return {"files": source_files.listing(connection, services.access, user_id)}


@router.get("/users")
def people(user_id: User, connection: Db, services: Shared) -> dict:
    """Everyone and their roles, with what each role allows, for an administrator.

    全員とその役割、そして役割ごとにできること。管理者向け。
    """
    return users.list_users(connection, services.access, user_id)


@router.post("/users/{person_id}/roles", dependencies=[Changing])
def grant(person_id: PathId, body: RoleIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Give a person a role. The rules (an administrator, never to themselves) are in `access.users`.

    人に役割を付ける。決まり（管理者だけ、自分には付けられない）は `access.users` にある。
    """
    users.grant_role(connection, services.access, user_id, person_id, body.role)
    return users.list_users(connection, services.access, user_id)


@router.post("/users/{person_id}/roles/revoke", dependencies=[Changing])
def revoke(person_id: PathId, body: RoleIn, user_id: User, connection: Db, services: Shared) -> dict:
    """Take a role away from a person. It holds from that person's next request on.

    人から役割を外す。その人の次のリクエストから効く。
    """
    users.revoke_role(connection, services.access, user_id, person_id, body.role)
    return users.list_users(connection, services.access, user_id)
