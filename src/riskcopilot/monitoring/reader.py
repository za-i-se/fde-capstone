"""The database role a dashboard reads with: the views of the schema `metrics`, and nothing else.

    uv run python -m riskcopilot.monitoring.reader

Grafana does not check what a query does, so the role it logs in with must not be able to do or
see more than a dashboard needs. This role:

- can use the schema `metrics` and read its views (migration 0019); it has no right on any table,
  on the vault, or to write anything;
- runs every transaction read-only, gives up on a statement after five seconds, and may hold at
  most five connections, so that a heavy panel cannot get in the way of the application;
- reads "now" from the view `metrics.clock`, which this module sets to the application's clock
  (APP_NOW). The dashboards then count deadlines and ages at the same "now" as the application does.

The role is made here and not in a migration because its password and the clock belong to the
environment. `make migrate` calls this whenever METRICS_DB_PASSWORD is set, so a new view is
readable as soon as it exists.

ダッシュボードがデータベースを読むときの役割: schema `metrics` の view だけを読める。ほかは何もできない。

Grafana は、クエリが何をするかを確かめない。だから、Grafana がログインする役割は、ダッシュボードに必要な
こと以上を、できても見えてもいけない。この役割は:

- schema `metrics` を使え、その view を読める（migration 0019）。表にも、vault にも権限がなく、何も書けない。
- どのトランザクションも読み取り専用で動き、5 秒かかる文はあきらめ、接続は多くても 5 本。重い panel が、
  アプリのじゃまをしないようにするため。
- 「いま」を、view `metrics.clock` から読む。このモジュールが、それをアプリの時計（APP_NOW）に合わせる。
  だから、ダッシュボードは、アプリと同じ「いま」で、期限や経過時間を数える。

この役割を migration ではなくここで作るのは、パスワードと時計が、環境のものだから。`make migrate` は、
METRICS_DB_PASSWORD が設定されていれば、毎回これを呼ぶ。だから、新しい view は、できたらすぐに読める。
"""

import logging
from datetime import datetime

import psycopg
from psycopg import sql

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.disputes.deadlines import now_for

logger = logging.getLogger(__name__)

SCHEMA = "metrics"
STATEMENT_TIMEOUT = "5s"
CONNECTION_LIMIT = 5


def ensure_reader(conninfo: str, role: str, password: str, app_now: datetime | None = None) -> None:
    """Create the reader role, or bring an existing one up to date: password, limits, clock, grants.

    In: the owner's connection string, the role's name and password, and the application's set
    clock (None: the role's "now" is the real time). The password is sent as a quoted literal
    inside the statement, because PostgreSQL does not accept a parameter there; it is never logged.

    読む役割を作る。すでにあれば、最新にする: パスワード、上限、時計、権限。

    入力: 持ち主の接続の文字列、役割の名前とパスワード、アプリの決めた時計（None: 役割の「いま」は本当の
    時刻）。PostgreSQL はこの文でパラメーターを受け付けないので、パスワードは引用符つきの値として文の中に
    入れて送る。ログには書かない。
    """
    name = sql.Identifier(role)
    with psycopg.connect(conninfo) as connection:
        database = sql.Identifier(connection.info.dbname)
        exists = connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = "ALTER ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT {}"
        if not exists:
            verb = "CREATE ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT {}"
        connection.execute(sql.SQL(verb).format(name, sql.Literal(password), sql.Literal(CONNECTION_LIMIT)))
        # The settings hold for this database only, so that one server can keep several environments.
        # 設定は、このデータベースにだけ効く。1つのサーバーに、いくつかの環境を置けるようにするため。
        for setting, value in (
            ("default_transaction_read_only", "on"),
            ("statement_timeout", STATEMENT_TIMEOUT),
        ):
            connection.execute(
                sql.SQL("ALTER ROLE {} IN DATABASE {} SET {} = {}").format(
                    name, database, sql.SQL(setting), sql.Literal(value)
                )
            )
        connection.execute("UPDATE dashboard_clock SET app_now = %s", (app_now,))
        connection.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, name))
        connection.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), name))
        connection.execute(
            sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(SCHEMA), name)
        )


def main() -> None:
    """Command-line entry point: make or update the reader role of the configured database.

    コマンドラインの入口: 設定されたデータベースの、読む役割を作る。または、最新にする。
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    if settings.metrics_db_password is None:
        raise RuntimeError("METRICS_DB_PASSWORD must be set (run `make setup`)")
    ensure_reader(
        owner_conninfo(settings),
        settings.metrics_db_user,
        settings.metrics_db_password.get_secret_value(),
        settings.app_now,
    )
    logger.info("reader role %s is up to date (clock: %s)", settings.metrics_db_user, now_for(settings))


if __name__ == "__main__":
    main()
