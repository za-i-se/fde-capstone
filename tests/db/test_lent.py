"""The lent connection: taken from the pool on first use, given back committed or rolled back.

貸し出す接続: 最初に使うときにプールから取り、確定して、または取り消して返す。
"""

from riskcopilot.db.lent import LentConnection


class _Connection:
    """A stand-in connection that remembers what was done to it. / された操作を覚える、代役の接続。"""

    def __init__(self) -> None:
        """Nothing done yet. / まだ何もしていない。"""
        self.done: list[str] = []

    def execute(self, query: str) -> str:
        """Remember the query. / 問い合わせを覚える。"""
        self.done.append(query)
        return query

    def commit(self) -> None:
        """Remember the commit. / 確定を覚える。"""
        self.done.append("commit")

    def rollback(self) -> None:
        """Remember the rollback. / 取り消しを覚える。"""
        self.done.append("rollback")


class _Pool:
    """A stand-in pool that keeps what is taken and given back. / 貸し借りを覚える代役のプール。"""

    def __init__(self) -> None:
        """No connection out yet. / まだ1本も貸していない。"""
        self.taken: list[_Connection] = []
        self.returned: list[_Connection] = []

    def getconn(self) -> _Connection:
        """Lend a new connection. / 新しい接続を貸す。"""
        self.taken.append(_Connection())
        return self.taken[-1]

    def putconn(self, connection: _Connection) -> None:
        """Take a connection back. / 接続を返してもらう。"""
        self.returned.append(connection)


def test_a_lent_connection_is_taken_on_first_use_given_back_committed_and_taken_anew():
    """Nothing is taken until used; `give_back` commits and returns it; later use takes another.

    使うまでは何も取らない。`give_back` は確定して返す。その後に使えば、別の接続を取る。
    """
    pool = _Pool()
    lent = LentConnection(pool)
    assert not lent.held and pool.taken == []

    lent.execute("SELECT 1")
    assert lent.held and len(pool.taken) == 1
    lent.give_back()
    assert not lent.held and pool.returned == pool.taken
    assert pool.taken[0].done == ["SELECT 1", "commit"]

    lent.execute("SELECT 2")
    lent.give_back(ok=False)
    assert len(pool.taken) == 2 and pool.taken[1].done == ["SELECT 2", "rollback"]
    assert pool.returned == pool.taken


def test_giving_back_a_connection_never_taken_does_nothing():
    """`give_back` without a connection taken neither takes nor returns one.

    接続を取っていないときの `give_back` は、取りも返しもしない。
    """
    pool = _Pool()
    LentConnection(pool).give_back()
    assert pool.taken == pool.returned == []
