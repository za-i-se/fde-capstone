"""The vault and the mask table, stored in PostgreSQL.

`PostgresVault` implements the `Vault` interface of the protection layer on the table
`vault.entries`. Only the owner role can use it: the application role has no right on the schema.

Protecting one file produces tens of thousands of values. Writing each one in its own round trip
would be slow, so new entries are collected and written together by `flush()`, which the ingestion
runner calls inside the same transaction as the records they belong to. A record and its vault
entries are therefore stored together or not at all.

保管庫と、マスクの表。PostgreSQL に置く。

`PostgresVault` は、保護の層の `Vault` の窓口を、`vault.entries` の表の上に実装する。
使えるのは持ち主の役割だけ。アプリ用の役割は、このスキーマに何の権限も持たない。

ファイル1つを保護すると、数万個の値が出る。1つずつ別々に書くと遅いので、新しいエントリは
ためておき、`flush()` でまとめて書く。取り込みの部品は、これを、そのエントリが属するレコードと
同じトランザクションの中で呼ぶ。だから、レコードとその保管庫のエントリは、一緒に保存されるか、
どちらも保存されないかのどちらかになる。
"""

import psycopg

from riskcopilot.protection.tokens import Kind
from riskcopilot.protection.vault import VaultCipher


class PostgresVault:
    """A vault whose encrypted entries live in the table `vault.entries`.

    暗号化したエントリを `vault.entries` の表に持つ保管庫。
    """

    def __init__(self, connection: psycopg.Connection, key: bytes) -> None:
        """Take an owner-role connection and the 32-byte vault key.

        持ち主の役割の接続と、32 バイトの保管庫の鍵を受け取る。
        """
        self._connection = connection
        self._cipher = VaultCipher(key)
        self._pending: dict[str, tuple[str, bytes]] = {}
        self._stored: set[str] = set()

    def put(self, token: str, kind: Kind, value: str) -> None:
        """Encrypt `value` and queue it for storage under `token` (written by the next `flush`).

        A token that this object has already stored or queued is skipped without encrypting again.

        `value` を暗号化し、`token` に対応づけて保存する予定に入れる（次の `flush` で書く）。

        このオブジェクトがすでに保存したか、予定に入れたトークンは、暗号化し直さずに飛ばす。
        """
        if token in self._stored or token in self._pending:
            return
        self._pending[token] = (kind.value, self._cipher.seal(token, kind, value))

    def flush(self) -> int:
        """Write the queued entries. An entry whose token is already in the table is left as it is.

        Out: how many entries were sent. The caller commits or rolls back the transaction.

        予定に入れたエントリを書く。表にすでにあるトークンのエントリは、そのままにする。

        出力: 送ったエントリの数。トランザクションの確定と取り消しは、呼び出し側が行う。
        """
        rows = [(token, kind, blob) for token, (kind, blob) in self._pending.items()]
        if rows:
            with self._connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO vault.entries (token, kind, ciphertext) VALUES (%s, %s, %s) "
                    "ON CONFLICT (token) DO NOTHING",
                    rows,
                )
        self._stored.update(self._pending)
        self._pending.clear()
        return len(rows)

    def discard(self) -> None:
        """Forget the queued entries, after the transaction they belonged to was rolled back.

        予定に入れたエントリを捨てる。それが属していたトランザクションを取り消したあとに呼ぶ。
        """
        self._pending.clear()

    def reveal(self, token: str) -> str:
        """Decrypt and return the value stored under `token`. Raises KeyError if there is none.

        `token` に対応づけて保存した値を復号して返す。なければ KeyError を出す。
        """
        if token in self._pending:
            return self._cipher.open(token, self._pending[token][1])
        row = self._connection.execute(
            "SELECT ciphertext FROM vault.entries WHERE token = %s", (token,)
        ).fetchone()
        if row is None:
            raise KeyError(token)
        return self._cipher.open(token, bytes(row[0]))


class MaskStore:
    """Collects the display masks of tokens and writes them to `token_masks` in batches.

    トークンの表示用のマスクを集め、まとめて `token_masks` に書く。
    """

    def __init__(self, connection: psycopg.Connection) -> None:
        """Take the connection to write with.

        書き込みに使う接続を受け取る。
        """
        self._connection = connection
        self._pending: dict[str, str] = {}
        self._stored: set[str] = set()

    def add(self, masks: dict[str, str]) -> None:
        """Queue the masks of one protected record ({token: mask}).

        保護したレコード1件ぶんのマスク（{トークン: マスク}）を、書く予定に入れる。
        """
        for token, mask in masks.items():
            if token not in self._stored:
                self._pending[token] = mask

    def flush(self) -> int:
        """Write the queued masks; a token that already has a mask keeps it. Out: how many were sent.

        予定に入れたマスクを書く。すでにマスクがあるトークンは、そのままにする。出力: 送った数。
        """
        rows = [(token, token.split("_")[0], mask) for token, mask in self._pending.items()]
        if rows:
            with self._connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO token_masks (token, kind, mask) VALUES (%s, %s, %s) "
                    "ON CONFLICT (token) DO NOTHING",
                    rows,
                )
        self._stored.update(self._pending)
        self._pending.clear()
        return len(rows)

    def discard(self) -> None:
        """Forget the queued masks after a rollback.

        取り消しのあと、予定に入れたマスクを捨てる。
        """
        self._pending.clear()
