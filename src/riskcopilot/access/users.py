"""Users and their roles: creating people, granting and revoking roles, and the demo users.

Only an administrator changes roles, and never their own: a person who manages roles must not be
able to make themselves an approver. Every change is an audit row in the same transaction.

The merchant role and the staff roles never meet in one person: a person tied to a merchant
holds only the merchant role, and staff never hold it. Otherwise one grant would let a merchant
user read every merchant's cases.

利用者とその役割: 人を作る、役割を付ける・外す、見本の利用者。

役割を変えられるのは管理者だけで、自分の役割は変えられない: 役割を管理する人が、自分を承認者にできては
ならない。変更はどれも、同じトランザクションの中で、監査ログの行になる。

加盟店の役割と社員の役割が、1人の中で重なることはない: 加盟店に結び付いた人が持てるのは加盟店の役割だけで、
社員はそれを持てない。そうしないと、役割を1つ付けるだけで、加盟店ユーザーが全加盟店のケースを読めてしまう。
"""

import psycopg

from riskcopilot.access import audit
from riskcopilot.access.control import Access
from riskcopilot.access.roles import (
    ADMINISTRATOR,
    ANALYST,
    APPROVER_L1,
    APPROVER_L2,
    COMPLIANCE,
    MANAGE_USERS,
    MERCHANT_USER,
    PERMISSIONS,
    ROLES,
    SUPPORT_AGENT,
)

# The people of the demonstration. Three analysts and three approvers, so that "not the
# requester" and "two different approvers" can be shown. IDs name the role, not a person.
# デモの登場人物。アナリスト3人と承認者3人を用意し、「提案した本人ではない」と「別々の承認者2人」を
# 見せられるようにする。ID は、人ではなく役割を表す。
DEMO_USERS: tuple[tuple[str, str, str, str | None], ...] = (
    ("u-support-1", "Support agent 1", SUPPORT_AGENT, None),
    ("u-analyst-1", "Analyst 1", ANALYST, None),
    ("u-analyst-2", "Analyst 2", ANALYST, None),
    ("u-analyst-3", "Analyst 3", ANALYST, None),
    ("u-approver1-1", "Approver level 1", APPROVER_L1, None),
    ("u-approver2-1", "Approver level 2 (first)", APPROVER_L2, None),
    ("u-approver2-2", "Approver level 2 (second)", APPROVER_L2, None),
    ("u-merchant-20431", "Merchant user of M-20431", MERCHANT_USER, "M-20431"),
    ("u-merchant-20025", "Merchant user of M-20025", MERCHANT_USER, "M-20025"),
    ("u-admin-1", "Administrator 1", ADMINISTRATOR, None),
    ("u-compliance-1", "Compliance officer 1", COMPLIANCE, None),
)
BOOTSTRAP = "bootstrap"


def create_user(
    connection: psycopg.Connection,
    access: Access,
    admin_id: str,
    user_id: str,
    display_name: str,
    merchant_id: str | None = None,
) -> None:
    """Create a person without any role. Only an administrator may.

    役割のない人を1人作る。できるのは管理者だけ。
    """
    access.require(connection, admin_id, MANAGE_USERS, f"user:{user_id}")
    connection.execute(
        "INSERT INTO users (user_id, display_name, merchant_id) VALUES (%s, %s, %s)",
        (user_id, display_name, merchant_id),
    )
    audit.append(connection, admin_id, "user_created", resource=f"user:{user_id}")


def grant_role(
    connection: psycopg.Connection, access: Access, admin_id: str, user_id: str, role: str
) -> None:
    """Give a person a role. Only an administrator may, and not to themselves.

    The merchant role goes only to a person tied to a merchant, and no other role does.

    人に役割を付ける。できるのは管理者だけで、自分には付けられない。
    加盟店の役割を付けられるのは、加盟店に結び付いた人だけ。その人には、ほかの役割を付けられない。
    """
    merchant_id = _administrator_changing_someone_else(connection, access, admin_id, user_id, role)
    if (role == MERCHANT_USER) != (merchant_id is not None):
        access.deny(
            connection,
            admin_id,
            MANAGE_USERS,
            f"user:{user_id}",
            "The merchant role is only for a person of a merchant, and staff roles only for staff.",
            role=role,
        )
    connection.execute(
        "INSERT INTO user_roles (user_id, role, granted_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (user_id, role, admin_id),
    )
    audit.append(connection, admin_id, "role_granted", resource=f"user:{user_id}", detail={"role": role})


def revoke_role(
    connection: psycopg.Connection, access: Access, admin_id: str, user_id: str, role: str
) -> None:
    """Take a role away. It holds from the next check on, because roles are read at every check.

    役割を外す。役割は検査のたびに読むので、次の検査から効く。
    """
    _administrator_changing_someone_else(connection, access, admin_id, user_id, role)
    connection.execute("DELETE FROM user_roles WHERE user_id = %s AND role = %s", (user_id, role))
    audit.append(connection, admin_id, "role_revoked", resource=f"user:{user_id}", detail={"role": role})


def _administrator_changing_someone_else(
    connection: psycopg.Connection, access: Access, admin_id: str, user_id: str, role: str
) -> str | None:
    """Check that the caller manages users, that the role exists and that the change is not to themselves.

    Out: the merchant of the person who is changed (None for staff). An unknown person is a `LookupError`.

    呼んだ人が利用者を管理できること、その役割が存在すること、自分自身への変更でないことを確かめる。
    出力: 変更される人の加盟店（社員なら None）。知らない人なら `LookupError`。
    """
    access.require(connection, admin_id, MANAGE_USERS, f"user:{user_id}")
    if role not in ROLES:
        raise ValueError(f"unknown role: {role}")
    if admin_id == user_id:
        access.deny(
            connection,
            admin_id,
            MANAGE_USERS,
            f"user:{user_id}",
            "Nobody changes their own roles.",
            role=role,
        )
    person = connection.execute("SELECT merchant_id FROM users WHERE user_id = %s", (user_id,)).fetchone()
    if person is None:
        raise LookupError(f"user {user_id}")
    return person[0]


def list_users(connection: psycopg.Connection, access: Access, admin_id: str) -> dict:
    """Everyone and the roles they hold, with what each role allows. Only an administrator may read it.

    Out: {"users": [{user_id, display_name, merchant_id, active, roles}], "roles": {role: [permissions]}}.
    Example of one user: {"user_id": "u-analyst-1", "display_name": "Analyst 1", "merchant_id": None,
    "active": True, "roles": ["analyst"]}.

    全員と、それぞれが持つ役割、そして役割ごとにできること。読めるのは管理者だけ。
    """
    access.require(connection, admin_id, MANAGE_USERS, "users")
    rows = connection.execute(
        "SELECT u.user_id, u.display_name, u.merchant_id, u.active, "
        "coalesce(array_agg(r.role ORDER BY r.role) FILTER (WHERE r.role IS NOT NULL), '{}') "
        "FROM users u LEFT JOIN user_roles r USING (user_id) GROUP BY u.user_id ORDER BY u.user_id"
    ).fetchall()
    names = ("user_id", "display_name", "merchant_id", "active", "roles")
    return {
        "users": [dict(zip(names, row, strict=True)) for row in rows],
        "roles": {role: sorted(PERMISSIONS[role]) for role in ROLES},
    }


def seed_demo_users(connection: psycopg.Connection) -> int:
    """Create the demo users with their roles, if they are not there yet. Out: how many were created.

    This is the one place where roles are given without an administrator, because there is none
    before it ran. The audit log shows it as done by "bootstrap". A merchant user is created only
    if the merchant exists.

    見本の利用者を、役割と一緒に作る（まだいなければ）。出力: 作った人数。

    管理者なしで役割を付けるのは、ここだけ。これを動かす前には、管理者がいないため。監査ログには
    "bootstrap" が行ったこととして残る。加盟店ユーザーは、その加盟店が存在するときだけ作る。
    """
    merchants = {row[0] for row in connection.execute("SELECT merchant_id FROM merchants")}
    created = 0
    for user_id, name, role, merchant_id in DEMO_USERS:
        if merchant_id is not None and merchant_id not in merchants:
            continue
        inserted = connection.execute(
            "INSERT INTO users (user_id, display_name, merchant_id) VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING RETURNING user_id",
            (user_id, name, merchant_id),
        ).fetchone()
        if inserted is None:
            continue
        connection.execute(
            "INSERT INTO user_roles (user_id, role, granted_by) VALUES (%s, %s, %s)",
            (user_id, role, BOOTSTRAP),
        )
        audit.append(connection, BOOTSTRAP, "role_granted", resource=f"user:{user_id}", detail={"role": role})
        created += 1
    return created
