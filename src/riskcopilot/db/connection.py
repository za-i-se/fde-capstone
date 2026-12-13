"""Connection strings for the two database roles.

    owner         creates tables, ingests data and writes the vault (the only clear-data process)
    application   the worker and the API: reads protected tables, writes transactions, no vault

Each process connects with one of the two. Which one is decided where the process starts, never
by the data it handles.

2つのデータベースの役割の、接続の文字列。

    持ち主     表を作り、データを取り込み、保管庫に書く（平文を扱う唯一のプロセス）
    アプリ用   ワーカーと API: 保護した表を読み、取引を書く。保管庫には触れない

プロセスはどちらか一方でつなぐ。どちらを使うかは、プロセスの起動の時点で決まり、
扱うデータによって変わることはない。
"""

from psycopg.conninfo import make_conninfo

from riskcopilot.config import Settings


def owner_conninfo(settings: Settings) -> str:
    """The connection string of the owner role. Raises RuntimeError if its password is not set.

    持ち主の役割の接続の文字列。パスワードが設定されていなければ RuntimeError を出す。
    """
    if settings.postgres_password is None:
        raise RuntimeError("POSTGRES_PASSWORD must be set (run `make setup`)")
    return _conninfo(settings, settings.postgres_user, settings.postgres_password.get_secret_value())


def app_conninfo(settings: Settings) -> str:
    """The connection string of the application role. Raises RuntimeError if its password is not set.

    アプリ用の役割の接続の文字列。パスワードが設定されていなければ RuntimeError を出す。
    """
    if settings.app_db_password is None:
        raise RuntimeError("APP_DB_PASSWORD must be set (run `make setup`)")
    return _conninfo(settings, settings.app_db_user, settings.app_db_password.get_secret_value())


def _conninfo(settings: Settings, user: str, password: str) -> str:
    """A libpq connection string for `user` on the configured host, port and database.

    設定されたホスト・ポート・データベースに、`user` でつなぐための libpq の接続の文字列。
    """
    return make_conninfo(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=user,
        password=password,
    )
