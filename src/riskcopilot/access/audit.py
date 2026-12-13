"""The audit log: one row for everything a person did or was refused.

Rows are written by the database function `audit_append` and by nothing else. The table refuses
changes, and each row carries the hash of the one before it (migration 0010).

There are two ways to write, and the difference matters:

    append             inside the caller's transaction. Used when something was done: the change
                       and its audit row are committed together, or neither is.
    append_committed   on a connection of its own, committed at once. Used when something was
                       refused: the caller's transaction is about to be rolled back, and the
                       record of the attempt must survive that.

Values are never written here. A row refers to a record by its ID or its token.

監査ログ: 人が行ったこと、断られたことのすべてを、1行ずつ残す。

行を書くのは、データベースの関数 `audit_append` だけ。表は変更を断り、各行は、前の行のハッシュを持つ
（migration 0010）。

書き方は2つあり、その違いが大事:

    append             呼ぶ側のトランザクションの中で書く。何かが実行されたときに使う: 変更と監査ログの行は、
                       一緒に確定するか、どちらも確定しないか。
    append_committed   専用の接続で書き、すぐ確定する。何かが断られたときに使う: 呼ぶ側のトランザクションは
                       このあと取り消されるが、試みの記録は、それでも残らなければならない。

値そのものは、ここには書かない。行は、ID かトークンで記録を指す。
"""

from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

DONE = "done"
DENIED = "denied"
# A step that could not be carried out, or whose result did not match what was approved.
# 実行できなかった段階、または、結果が承認された内容と合わなかった段階。
FAILED = "failed"

_APPEND = "SELECT audit_append(%s, %s, %s, %s, %s::numeric, %s, %s)"


def append(
    connection: psycopg.Connection,
    actor: str,
    action: str,
    outcome: str = DONE,
    resource: str = "",
    amount: Decimal | None = None,
    reason: str = "",
    detail: dict | None = None,
) -> int:
    """Write one audit row inside the caller's transaction. Out: the number of the entry.

    呼ぶ側のトランザクションの中で、監査ログの行を1つ書く。出力: その行の番号。
    """
    parameters = (actor, action, outcome, resource, amount, reason, Jsonb(detail or {}))
    return connection.execute(_APPEND, parameters).fetchone()[0]


def append_committed(conninfo: str, actor: str, action: str, outcome: str = DENIED, **fields) -> int:
    """Write one audit row on a connection of its own and commit it at once.

    専用の接続で監査ログの行を1つ書き、すぐ確定する。
    """
    with psycopg.connect(conninfo) as connection:
        return append(connection, actor, action, outcome, **fields)


def first_broken_entry(connection: psycopg.Connection) -> int | None:
    """Check the hash chain. Out: the number of the first entry that does not add up, or None.

    A changed row, a removed row and a row put in between all break the chain at that place.
    What the chain cannot show is that rows were cut off its end; for that, the latest hash has
    to be kept somewhere else (in production: outside the database).

    ハッシュの鎖を確かめる。出力: つじつまの合わない最初の行の番号。すべて合っていれば None。

    行の書き換え、行の削除、途中への差し込みは、どれもその場所で鎖を切る。鎖で分からないのは、
    末尾の行が切り落とされたこと。それを知るには、最新のハッシュを別の場所に持つ必要がある
    （本番では、データベースの外）。
    """
    return connection.execute("SELECT audit_verify()").fetchone()[0]
