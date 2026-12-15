"""Apply the numbered SQL files in db/migrations/ to the database, each exactly once.

    uv run python -m riskcopilot.db.migrate

A file is applied inside a transaction together with the note that it was applied, so a file is
either fully applied or not at all. The table `schema_migrations` remembers what has been done;
running the command again does nothing. Files are never edited after they are applied: a change
to the schema is a new file with the next number.

Before the files, the runner makes sure that the application role exists and has the configured
password. The role's rights are granted by a migration file, which refers to it as {app_role}.

There is no "downgrade". To rebuild the schema, the database is emptied and ingested again, which
is possible here because all data is generated.

db/migrations/ にある番号つきの SQL ファイルを、それぞれちょうど1回、データベースに適用する。

ファイルは、「適用した」という記録と一緒に1つのトランザクションで適用する。だから、ファイルは
全部適用されるか、まったく適用されないかのどちらかになる。何を適用したかは `schema_migrations` の
表が覚えていて、コマンドをもう一度実行しても何も起きない。適用したファイルは、あとから書き換えない。
表の形を変えるときは、次の番号の新しいファイルを足す。

ファイルを適用する前に、アプリ用の役割があり、設定したパスワードになっていることを確かめる。
その役割の権限は、変更のファイルが与える（ファイルの中では {app_role} と書く）。

「取り消し」はない。表を作り直すときは、データベースを空にして取り込み直す。
データがすべて生成したものなので、ここではそれができる。
"""

import argparse
import logging
from pathlib import Path

import psycopg
from psycopg import sql

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo

MIGRATIONS = Path(__file__).parent / "migrations"
logger = logging.getLogger(__name__)


def migrate(conninfo: str, app_role: str, app_password: str) -> list[str]:
    """Bring the database up to date.

    In: the owner's connection string, and the name and password of the application role.
    Out: the names of the files applied by this call (empty when the database was up to date).

    データベースを最新の状態にする。

    入力: 持ち主の接続の文字列と、アプリ用の役割の名前とパスワード。
    出力: この呼び出しで適用したファイルの名前（すでに最新だったときは空）。
    """
    applied_now = []
    with psycopg.connect(conninfo) as connection:
        _ensure_role(connection, app_role, app_password)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        connection.commit()
        done = {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
        role = sql.Identifier(app_role).as_string(connection)
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            statements = path.read_text(encoding="utf-8").replace("{app_role}", role)
            with connection.transaction():
                connection.execute(statements)
                connection.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.name,))
            applied_now.append(path.name)
    return applied_now


def _ensure_role(connection: psycopg.Connection, role: str, password: str) -> None:
    """Create the application role, or set its password if it already exists.

    The password is sent as a quoted literal inside the statement, because PostgreSQL does not
    accept a parameter there. It is never logged by this code.

    アプリ用の役割を作る。すでにあれば、パスワードを設定し直す。

    PostgreSQL はこの文でパラメーターを受け付けないので、パスワードは引用符つきの値として
    文の中に入れて送る。このコードがパスワードをログに書くことはない。
    """
    exists = connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
    verb = sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}" if exists else "CREATE ROLE {} LOGIN PASSWORD {}")
    connection.execute(verb.format(sql.Identifier(role), sql.Literal(password)))
    connection.commit()


def reset(conninfo: str) -> None:
    """Drop everything this application created in the database, so that `migrate` starts from nothing.

    This deletes all ingested data. It exists because there is no downgrade: after a change to how
    records are protected or stored, the generated dataset is simply ingested again.

    このアプリがデータベースに作ったものをすべて消し、`migrate` が何もない状態から始められるようにする。

    取り込んだデータはすべて消える。取り消しの仕組みがないために用意してある: レコードの保護や保存の
    しかたを変えたあとは、生成したデータセットをもう一度取り込むだけでよい。
    """
    with psycopg.connect(conninfo) as connection:
        connection.execute("DROP SCHEMA IF EXISTS vault CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS simulator CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS metrics CASCADE")
        connection.execute("DROP SCHEMA public CASCADE")
        connection.execute("CREATE SCHEMA public")


def main() -> None:
    """Command-line entry point: migrate the configured database and report what was applied.

    With `--reset`, everything is dropped first. That is refused outside a local or CI environment.

    コマンドラインの入口: 設定されたデータベースを最新にし、何を適用したかを報告する。

    `--reset` を付けると、先にすべてを消す。ローカルと CI 以外の環境では、これを拒否する。
    """
    parser = argparse.ArgumentParser(description="Apply the SQL migrations.")
    parser.add_argument("--reset", action="store_true", help="drop all tables and data first")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    if settings.app_db_password is None:
        raise RuntimeError("APP_DB_PASSWORD must be set (run `make setup`)")
    if args.reset:
        if settings.app_env not in ("local", "ci"):
            raise RuntimeError("--reset is only allowed when APP_ENV is local or ci")
        reset(owner_conninfo(settings))
        logger.info("dropped all tables and data")
    applied = migrate(
        owner_conninfo(settings), settings.app_db_user, settings.app_db_password.get_secret_value()
    )
    logger.info("applied: %s", ", ".join(applied) if applied else "nothing (already up to date)")
    if settings.metrics_db_password is not None:
        # The role a dashboard reads with is kept in step here, so that a new view is readable at once.
        # ダッシュボードが読むときの役割を、ここで最新にする。新しい view を、すぐに読めるようにするため。
        from riskcopilot.monitoring.reader import ensure_reader

        ensure_reader(
            owner_conninfo(settings),
            settings.metrics_db_user,
            settings.metrics_db_password.get_secret_value(),
            settings.app_now,
        )
        logger.info("reader role %s is up to date", settings.metrics_db_user)


if __name__ == "__main__":
    main()
