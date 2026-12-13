"""Shared by the evidence scripts: make an attempt that has to be refused and keep what it left behind.

    from attempts import Recorder      # works because a script's own folder is on the import path

証拠を作るスクリプトで共有するもの: 断られなければならない試みを行い、あとに残ったものを取っておく。
"""

import psycopg

from riskcopilot.access.control import AccessDenied


class Recorder:
    """Makes attempts and collects, for each, the answer and the audit rows it left behind.

    試みを行い、それぞれについて、答えと、あとに残った監査ログの行を集める。
    """

    def __init__(self, conninfo: str) -> None:
        """Remember how to read the audit log. / 監査ログの読み方を覚える。"""
        self.conninfo = conninfo
        self.attempts: list[dict] = []

    def last_entry(self) -> int:
        """The number of the newest committed audit row.

        確定済みの、いちばん新しい監査ログの行の番号。
        """
        with psycopg.connect(self.conninfo) as connection:
            return connection.execute("SELECT coalesce(max(entry_id), 0) FROM audit_log").fetchone()[0]

    def rows_since(self, entry_id: int, actor: str) -> list[dict]:
        """The person's committed audit rows after a given entry.

        指定した行より後の、その人の監査ログの行。
        """
        with psycopg.connect(self.conninfo) as connection:
            rows = connection.execute(
                "SELECT entry_id, action, outcome, resource, detail->>'why' FROM audit_log "
                "WHERE entry_id > %s AND actor = %s ORDER BY entry_id",
                (entry_id, actor),
            ).fetchall()
        names = ("entry_id", "action", "outcome", "resource", "why")
        return [dict(zip(names, row, strict=True)) for row in rows]

    def must_fail(self, test: str, who: str, what: str, attempt) -> None:
        """Make an attempt that has to be refused, and record how it went.

        断られなければならない試みを行い、どうなったかを記録する。
        """
        before = self.last_entry()
        try:
            attempt()
            answer, refused = "THE ATTEMPT SUCCEEDED", False
        except AccessDenied as denied:
            answer, refused = denied.reason, True
        logged = self.rows_since(before, who)
        self.attempts.append(
            {
                "test": test,
                "who": who,
                "attempt": what,
                "refused": refused,
                "answer": answer,
                "logged": bool(logged) and all(row["outcome"] == "denied" for row in logged),
                "audit_rows": logged,
            }
        )
