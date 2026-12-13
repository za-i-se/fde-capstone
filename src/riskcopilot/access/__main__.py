"""Command-line entry point for access control: demo users, the audit log and its check.

    uv run python -m riskcopilot.access seed-demo-users   # create the demo users with their roles
    uv run python -m riskcopilot.access set-demo-passwords  # let them log in (password from .env)
    uv run python -m riskcopilot.access users             # who exists and which roles they hold
    uv run python -m riskcopilot.access audit --limit 20  # the latest audit rows
    uv run python -m riskcopilot.access verify-audit      # check the hash chain of the audit log

アクセス制御のコマンドラインの入口: 見本の利用者、監査ログ、その検証。
"""

import argparse
import logging
import sys

import psycopg

from riskcopilot.access.audit import first_broken_entry
from riskcopilot.access.sessions import set_password
from riskcopilot.access.users import DEMO_USERS, seed_demo_users
from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo, owner_conninfo
from riskcopilot.log_safety import install_log_redaction

logger = logging.getLogger("riskcopilot.access")


def main() -> int:
    """Read the options and run one command. Connects as the application role.

    オプションを読み、コマンドを1つ実行する。アプリ用の役割でつなぐ。
    """
    parser = argparse.ArgumentParser(description="Users, roles and the audit log.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed-demo-users", help="create the demo users with their roles")
    commands.add_parser("set-demo-passwords", help="give the demo users the password of DEMO_USER_PASSWORD")
    commands.add_parser("users", help="list the users and their roles")
    log = commands.add_parser("audit", help="show the latest audit rows")
    log.add_argument("--limit", type=int, default=20)
    commands.add_parser("verify-audit", help="check the hash chain of the audit log")
    args = parser.parse_args()

    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    if args.command == "set-demo-passwords":
        # Passwords are set as the owner role; the application role cannot change them.
        # パスワードは、持ち主の役割で設定する。アプリ用の役割は、変えられない。
        if settings.demo_user_password is None:
            raise RuntimeError("DEMO_USER_PASSWORD must be set (run `make setup`)")
        with psycopg.connect(owner_conninfo(settings)) as owner:
            for user_id, *_ in DEMO_USERS:
                set_password(owner, user_id, settings.demo_user_password.get_secret_value())
        logger.info("set the password of %s demo users (the value is in .env, not shown)", len(DEMO_USERS))
        return 0
    with psycopg.connect(app_conninfo(settings)) as connection:
        if args.command == "seed-demo-users":
            logger.info("created %s demo users", seed_demo_users(connection))
        elif args.command == "users":
            for row in connection.execute(
                "SELECT u.user_id, u.display_name, coalesce(u.merchant_id, ''), u.active, "
                "coalesce(string_agg(r.role, ', ' ORDER BY r.role), '') FROM users u "
                "LEFT JOIN user_roles r USING (user_id) GROUP BY u.user_id ORDER BY u.user_id"
            ):
                logger.info("%-20s %-30s %-8s active=%s  %s", *row)
        elif args.command == "audit":
            rows = connection.execute(
                "SELECT entry_id, occurred_at, actor, action, outcome, resource, "
                "coalesce(detail->>'why', '') "
                "FROM audit_log ORDER BY entry_id DESC LIMIT %s",
                (args.limit,),
            ).fetchall()
            for entry_id, at, *rest in reversed(rows):
                logger.info("%5s %s %-18s %-22s %-6s %s %s", entry_id, f"{at:%Y-%m-%d %H:%M:%S}", *rest)
        else:
            broken = first_broken_entry(connection)
            total = connection.execute("SELECT count(*) FROM audit_log").fetchone()[0]
            if broken is not None:
                logger.info("FAIL: the chain breaks at entry %s (of %s)", broken, total)
                return 1
            logger.info("PASS: all %s audit rows link up and match their hashes", total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
