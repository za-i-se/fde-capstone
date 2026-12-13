"""The access check: may this person do this? One function answers, and every entry point asks it.

Two rules make the answer hard to get around.

- Roles are read from the database at every check. Nothing holds on to them. A person whose role
  was revoked is refused at the next call, whatever session or object they still hold.
- A refusal is always recorded. The work in progress is rolled back first, and the record is then
  written on a connection of its own. A refused request leaves nothing behind except that record.

権限の検査: この人は、これをしてよいか。答えるのは1つの関数で、すべての入口がそれに尋ねる。

答えをすり抜けにくくしている決まりが2つある。

- 役割は、検査のたびにデータベースから読む。どこにも持っておかない。役割を外された人は、どんなセッションや
  オブジェクトをまだ持っていても、次の呼び出しで断られる。
- 断ったことは、必ず記録する。進行中の作業を先に取り消し、そのあと、専用の接続で記録を書く。
  断られた依頼があとに残すのは、その記録だけ。
"""

from dataclasses import dataclass

import psycopg

from riskcopilot.access import audit
from riskcopilot.access.roles import permissions_of


class AccessDenied(Exception):
    """The person may not do this. `reason` is a sentence that can be shown to them.

    その人は、これをしてはいけない。`reason` は、本人に見せてよい文。
    """

    def __init__(self, reason: str) -> None:
        """Keep the reason. / 理由を持つ。"""
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Actor:
    """A person as the database describes them at this moment: roles and, for a merchant user, the merchant.

    いまこの時点で、データベースが述べているとおりの人: 役割と、加盟店ユーザーなら、その加盟店。
    """

    user_id: str
    roles: frozenset[str]
    merchant_id: str | None

    def may(self, permission: str) -> bool:
        """Whether one of the person's roles holds the permission. / 役割のどれかが、その権限を持つか。"""
        return permission in permissions_of(self.roles)


class Access:
    """The access check, bound to the connection string on which refusals are recorded.

    権限の検査。断ったことを記録するための接続の文字列を持つ。
    """

    def __init__(self, audit_conninfo: str) -> None:
        """Remember where refusals are written. / 断ったことを書く先を覚える。"""
        self.audit_conninfo = audit_conninfo

    def actor(self, connection: psycopg.Connection, user_id: str) -> Actor:
        """Read the person from the database, now. An unknown or inactive person has no roles.

        その人を、いま、データベースから読む。知らない人や、無効にされた人は、役割を持たない。
        """
        row = connection.execute(
            "SELECT u.merchant_id, coalesce(array_agg(r.role) FILTER (WHERE r.role IS NOT NULL), '{}') "
            "FROM users u LEFT JOIN user_roles r USING (user_id) "
            "WHERE u.user_id = %s AND u.active GROUP BY u.user_id",
            (user_id,),
        ).fetchone()
        if row is None:
            return Actor(user_id, frozenset(), None)
        return Actor(user_id, frozenset(row[1]), row[0])

    def require(
        self, connection: psycopg.Connection, user_id: str, permission: str, resource: str = ""
    ) -> Actor:
        """Return the person if they hold the permission; otherwise record the refusal and raise.

        In: a connection, the person's ID, the permission, and what it was wanted for.
        Out: the `Actor`, read from the database in this call.

        その人が権限を持っていれば、その人を返す。持っていなければ、断ったことを記録して、例外を出す。
        """
        actor = self.actor(connection, user_id)
        if not actor.may(permission):
            self.deny(connection, user_id, permission, resource, "The role required for this is missing.")
        return actor

    def deny(
        self,
        connection: psycopg.Connection | None,
        user_id: str,
        action: str,
        resource: str,
        why: str,
        **detail,
    ) -> None:
        """Roll back the work in progress, record the refusal on its own connection, and raise `AccessDenied`.

        The rollback comes first for two reasons. A refused request must leave nothing behind. And
        the work's transaction may hold the lock that orders audit rows; the record of the refusal
        would wait for it forever.

        進行中の作業を取り消し、断ったことを専用の接続で記録し、`AccessDenied` を出す。

        取り消しを先にする理由は2つ。断られた依頼は、何も残してはならない。そして、作業のトランザクションは、
        監査ログの行の順番を決めるロックを持っていることがある。断ったことの記録が、それを待ち続けてしまう。
        """
        if connection is not None:
            connection.rollback()
        audit.append_committed(
            self.audit_conninfo,
            user_id,
            action,
            audit.DENIED,
            resource=resource,
            detail={"why": why, **detail},
        )
        raise AccessDenied(why)
