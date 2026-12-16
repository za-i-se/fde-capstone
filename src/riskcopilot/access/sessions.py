"""Login and sessions: who is asking.

    login(user, password) --> a random token for the browser's cookie; its hash in `sessions`
    user_of(token)        --> the user ID, while the session is alive; otherwise None

A session answers one question only: who is asking. What that person may do is decided at every
check from their roles (`Access`), as before. So a revoked role stops working at the next request
although the session lives on, and a deactivated user's session stops being a session.

A session ends on logout, after 30 minutes without a request, 8 hours after the login, or when the
user is deactivated. Five wrong passwords for one user within 15 minutes lock the login for that
user until the 15 minutes are over. Every login, refused login and logout is an audit row.

Passwords are stored as scrypt hashes with a salt of their own. The password itself, and the
session token, are never logged and never written to the audit log.

ログインとセッション: 誰が頼んでいるか。

セッションが答える問いは、1つだけ: 誰が頼んでいるか。その人に何ができるかは、これまでどおり、検査のたびに
役割から決まる（`Access`）。だから、外された役割は、セッションが生きていても、次のリクエストから効かない。
無効にされた利用者のセッションは、セッションではなくなる。

セッションが終わるのは、ログアウトしたとき、リクエストのないまま 30 分たったとき、
ログインから 8 時間たったとき、利用者が無効にされたとき。
同じ利用者へのパスワードの誤りが 15 分に 5 回あると、その 15 分が終わるまで、
その利用者のログインを断る。ログイン、断ったログイン、ログアウトは、どれも監査ログの行になる。

パスワードは、それぞれの salt を付けた scrypt のハッシュで保存する。
パスワードそのものと、セッションのトークンは、ログにも監査ログにも書かない。
"""

import base64
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

import psycopg

from riskcopilot.access import audit

SESSION_IDLE = timedelta(minutes=30)
SESSION_MAX = timedelta(hours=8)
LOCK_AFTER = 5
LOCK_WINDOW = timedelta(minutes=15)
WRONG = "The user name or the password is wrong."
LOCKED = "Too many failed logins. Try again in 15 minutes."
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
_USER_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
# Checked when the user is unknown, so that the answer takes as long as for a known user.
# 利用者が存在しないときに照合する値。知っている利用者のときと、答えにかかる時間をそろえるため。
_NOBODY = "scrypt$AAAAAAAAAAAAAAAAAAAAAA==$" + base64.b64encode(bytes(32)).decode()


class LoginRefused(Exception):
    """The login failed. `reason` can be shown; it does not say whether the user exists.

    ログインに失敗した。`reason` は見せてよい。利用者が存在するかどうかは、そこからは分からない。
    """

    def __init__(self, reason: str) -> None:
        """Keep the reason. / 理由を持つ。"""
        super().__init__(reason)
        self.reason = reason


def hash_password(password: str) -> str:
    """A scrypt hash of a password with a fresh salt, as "scrypt$<salt>$<hash>" (both base64).

    新しい salt を付けた、パスワードの scrypt のハッシュ。形は "scrypt$<salt>$<hash>"（どちらも base64）。
    """
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    """Whether a password matches a stored hash. A missing or malformed hash matches nothing.

    パスワードが、保存されているハッシュと合うかどうか。ハッシュがない、または形が崩れているときは、何とも合わない。
    """
    try:
        scheme, salt, expected = (stored or "").split("$")
        salt, expected = base64.b64decode(salt), base64.b64decode(expected)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT), expected)


def set_password(connection: psycopg.Connection, user_id: str, password: str) -> None:
    """Store a new password hash for a user. Needs the owner role; the application role cannot.

    利用者の新しいパスワードのハッシュを保存する。持ち主の役割が要る。アプリ用の役割には、できない。
    """
    connection.execute(
        "UPDATE users SET password_hash = %s WHERE user_id = %s", (hash_password(password), user_id)
    )


def _hash(token: str) -> str:
    """The form in which a session token is stored. / セッションのトークンを保存するときの形。"""
    return hashlib.sha256(token.encode()).hexdigest()


def login(conninfo: str, user_id: str, password: str) -> str:
    """Check a password and open a session. Out: the token for the browser's cookie.

    In: the application role's connection string, the user ID and the password as typed.
    Raises `LoginRefused` with the same sentence for an unknown user, a wrong password and an
    inactive user. Works on a connection of its own, so that the audit row of a refused login is
    committed whatever the caller does next.

    パスワードを確かめ、セッションを開く。出力: ブラウザの Cookie に入れるトークン。

    存在しない利用者、誤ったパスワード、無効な利用者には、同じ文の `LoginRefused` を出す。
    専用の接続で動く。断ったログインの監査ログの行が、呼んだ側がそのあと何をしても、確定されるようにするため。
    """
    # What is typed into the user field may be anything, also somebody's email address. Only a
    # value that looks like one of our user IDs is written to the audit log.
    # 利用者の欄には、何でも入力されうる（誰かのメールアドレスも）。監査ログに書くのは、
    # 私たちの利用者 ID の形をした値だけ。
    actor = user_id if _USER_ID.fullmatch(user_id) else "unknown"
    with psycopg.connect(conninfo) as connection:
        failures = connection.execute(
            "SELECT count(*) FROM audit_log WHERE actor = %s AND action = 'login' AND outcome = 'denied' "
            "AND detail->>'why' = 'wrong' AND occurred_at > now() - %s "
            "AND entry_id > coalesce((SELECT max(entry_id) FROM audit_log "
            "                         WHERE actor = %s AND action = 'login' AND outcome = 'done'), 0)",
            (actor, LOCK_WINDOW, actor),
        ).fetchone()[0]
        if failures >= LOCK_AFTER:
            audit.append(connection, actor, "login", audit.DENIED, detail={"why": "locked"})
            connection.commit()
            raise LoginRefused(LOCKED)
        row = connection.execute(
            "SELECT password_hash, active FROM users WHERE user_id = %s", (user_id,)
        ).fetchone()
        stored, active = row if row is not None else (_NOBODY, False)
        if not (verify_password(password, stored) and active):
            audit.append(connection, actor, "login", audit.DENIED, detail={"why": "wrong"})
            connection.commit()
            raise LoginRefused(WRONG)
        token = secrets.token_urlsafe(32)
        connection.execute(
            "INSERT INTO sessions (session_hash, user_id, expires_at) VALUES (%s, %s, now() + %s)",
            (_hash(token), user_id, SESSION_MAX),
        )
        audit.append(connection, user_id, "login")
    return token


# A live session of a token: read and marked as seen now, or only read. The conditions are the same
# in both; a test keeps them equal.
# トークンの生きているセッション: 読んで「いま見られた」と印を付けるか、読むだけか。条件は、どちらも同じ。
# テストが、同じであることを保つ。
_SEEN = (
    "UPDATE sessions s SET last_seen_at = now() FROM users u "
    "WHERE s.session_hash = %s AND u.user_id = s.user_id AND u.active AND s.ended_at IS NULL "
    "AND s.expires_at > now() AND s.last_seen_at > now() - %s RETURNING s.user_id"
)
_READ = (
    "SELECT s.user_id FROM sessions s, users u "
    "WHERE s.session_hash = %s AND u.user_id = s.user_id AND u.active AND s.ended_at IS NULL "
    "AND s.expires_at > now() AND s.last_seen_at > now() - %s"
)


def user_of(connection: psycopg.Connection, token: str | None, *, by_person: bool = True) -> str | None:
    """The user a session token belongs to, or None when there is no live session for it.

    A live session is one that was not ended, is younger than 8 hours, saw a request in the last
    30 minutes and belongs to an active user. A call counts as a request when a person caused it.
    With `by_person=False` (the page asking again by itself for the numbers it shows) the session
    is read and not touched, so that an open page at an empty desk still ends after 30 minutes.

    セッションのトークンが属する利用者。生きているセッションがなければ None。
    生きているセッションとは: 終わらされておらず、8 時間たっておらず、直近 30 分にリクエストがあり、
    有効な利用者のもの。人が起こした呼び出しは、リクエスト1回として数える。
    `by_person=False`（ページが、出している数字を自分で尋ね直すとき）は、セッションを読むだけで、触らない。
    誰もいない席で開いたままのページも、30 分で終わるようにするため。
    """
    if not token:
        return None
    row = connection.execute(_SEEN if by_person else _READ, (_hash(token), SESSION_IDLE)).fetchone()
    return None if row is None else row[0]


def logout(connection: psycopg.Connection, token: str | None) -> None:
    """End the session of a token, if there is one. The caller commits.

    トークンのセッションがあれば、終わらせる。確定は呼ぶ側。
    """
    if not token:
        return
    row = connection.execute(
        "UPDATE sessions SET ended_at = now() WHERE session_hash = %s AND ended_at IS NULL RETURNING user_id",
        (_hash(token),),
    ).fetchone()
    if row is not None:
        audit.append(connection, row[0], "logout")
