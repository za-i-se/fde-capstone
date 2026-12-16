"""A database connection that is borrowed from the pool only while it is used.

A copilot answer waits seconds for the model, two or three times. A connection held through those
waits is one that no other request can use: with 300 people, 641 of 812 requests for a connection
waited and 194 requests failed (docs/evidence/load-test.json). This connection is taken from the
pool when it is first used and given back, committed, before each wait.

使うあいだだけプールから借りる、データベースの接続。

コパイロットの答えは、モデルを数秒、2〜3回待つ。待つあいだも握った接続は、ほかのリクエストが使えない:
300 人のとき、接続を求めた 812 件のうち 641 件が待ち、194 件のリクエストが失敗した
（docs/evidence/load-test.json）。この接続は、最初に使うときにプールから取り、待つ前に確定して返す。
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg_pool import ConnectionPool


class LentConnection:
    """A connection taken from the pool on first use and handed back by `give_back`.

    Everything else is the connection's own: `execute`, `cursor`, `transaction`, `commit`.
    Work done before `give_back` is committed by it; work after it runs on a connection taken
    anew, in a transaction of its own.

    最初に使うときにプールから取り、`give_back` で返す接続。

    それ以外は、接続そのもの: `execute`、`cursor`、`transaction`、`commit`。`give_back` の前の仕事は、
    そこで確定する。後の仕事は、新しく取った接続の、別のトランザクションで動く。
    """

    def __init__(self, pool: ConnectionPool) -> None:
        """Remember the pool; take nothing from it yet. / プールを覚える。まだ何も取らない。"""
        self._pool = pool
        self._connection: psycopg.Connection | None = None

    @property
    def held(self) -> bool:
        """Whether a connection is taken from the pool now. / いま、プールから接続を取っているか。"""
        return self._connection is not None

    def __getattr__(self, name: str) -> Any:
        """The connection's own attribute, the connection taken first if need be.

        接続そのものの属性。必要なら、先に接続を取る。
        """
        if self._connection is None:
            self._connection = self._pool.getconn()
        return getattr(self._connection, name)

    def give_back(self, ok: bool = True) -> None:
        """Commit (or, when not `ok`, roll back) and return the connection to the pool, if one is held.

        接続を取っていれば、確定して（`ok` でなければ取り消して）、プールに返す。
        """
        connection, self._connection = self._connection, None
        if connection is None:
            return
        try:
            if ok:
                connection.commit()
            else:
                connection.rollback()
        finally:
            self._pool.putconn(connection)
