"""The token vault: the only place where a clear value is kept, and only encrypted.

A token cannot be turned back into its value by calculation. Where a person may need the value
again (to phone a customer, to name a mule account to its bank), the value is stored here under
its token, encrypted with AES-256-GCM. The token is bound to the ciphertext as associated data, so
an entry copied under another token does not decrypt.

Who may ask for a value, and the audit record of each unmask, are the job of the unmask service
(step 7). This module only stores and returns. Card numbers, CVVs, secrets, device fingerprints
and IP addresses are never stored (see `VAULTED` in tokens.py).

`InMemoryVault` keeps the entries in a dict and is used by tests. `PostgresVault` (db/vault_pg.py)
keeps them in the database. Both implement `Vault` and share `VaultCipher`.

トークンの保管庫: 平文の値を置く唯一の場所。それも、暗号化した形でだけ置く。

トークンは、計算では元の値に戻せない。人がもう一度その値を必要とする場合（顧客に電話する、
受け子の口座を銀行に伝える）に備えて、値をトークンに対応づけ、AES-256-GCM で暗号化してここに置く。
トークンは「関連データ」として暗号文に結びつけるので、別のトークンの下に写した暗号文は復号できない。

誰が値を求めてよいか、マスク解除のたびの監査の記録は、マスク解除のサービス（ステップ7）の仕事。
このモジュールは、保存して返すだけ。カード番号、CVV、シークレット、端末の指紋、IP アドレスは
決して保存しない（tokens.py の `VAULTED` を参照）。

`InMemoryVault` は、エントリを辞書に持ち、テストで使う。`PostgresVault`（db/vault_pg.py）は、
データベースに持つ。どちらも `Vault` を実装し、同じ `VaultCipher` を使う。
"""

import os
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from riskcopilot.protection.tokens import VAULTED, Kind

KEY_BYTES = 32
NONCE_BYTES = 12


class Vault(Protocol):
    """What every vault can do: store a value under its token, and give it back.

    どの保管庫にもできること: 値をトークンに対応づけて保存し、取り出す。
    """

    def put(self, token: str, kind: Kind, value: str) -> None:
        """Store `value` under `token`. Storing the same token again changes nothing.

        `value` を `token` に対応づけて保存する。同じトークンをもう一度保存しても、何も変わらない。
        """
        ...

    def reveal(self, token: str) -> str:
        """The clear value stored under `token`. Raises KeyError if there is none.

        `token` に対応づけて保存した平文の値。なければ KeyError を出す。
        """
        ...


class VaultCipher:
    """Encrypts and decrypts vault entries. Every vault implementation uses this one class.

    保管庫のエントリを暗号化し、復号する。どの保管庫の実装も、このクラス1つを使う。
    """

    def __init__(self, key: bytes) -> None:
        """Take the 32-byte encryption key. It is a different key from the token key.

        32 バイトの暗号化の鍵を受け取る。トークンの鍵とは別の鍵にする。
        """
        if len(key) != KEY_BYTES:
            raise ValueError(f"the vault key must be exactly {KEY_BYTES} bytes long")
        self._cipher = AESGCM(key)

    def seal(self, token: str, kind: Kind, value: str) -> bytes:
        """Encrypt `value` for storage under `token`; refuse a kind that must never be stored.

        Out: a fresh random nonce followed by the ciphertext. The token is bound to the
        ciphertext, and the error names the kind only, never the value.

        `value` を、`token` に対応づけて保存するために暗号化する。保存してはいけない種類は拒否する。

        出力: 新しいランダムな nonce と、それに続く暗号文。トークンは暗号文に結びつく。
        エラーには種類だけを書き、値は決して書かない。
        """
        if kind not in VAULTED:
            raise ValueError(f"values of kind {kind.name} are never stored in the vault")
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._cipher.encrypt(nonce, value.encode(), token.encode())

    def open(self, token: str, entry: bytes) -> str:
        """Decrypt an entry that was sealed for `token`. Fails if it was sealed for another token.

        `token` のために暗号化したエントリを復号する。別のトークンのためのものなら失敗する。
        """
        return self._cipher.decrypt(entry[:NONCE_BYTES], entry[NONCE_BYTES:], token.encode()).decode()


class InMemoryVault:
    """A vault that keeps its encrypted entries in memory (used by tests and measurements).

    暗号化したエントリをメモリに持つ保管庫（テストと測定で使う）。
    """

    def __init__(self, key: bytes) -> None:
        """Take the 32-byte encryption key.

        32 バイトの暗号化の鍵を受け取る。
        """
        self._cipher = VaultCipher(key)
        self._entries: dict[str, bytes] = {}

    def put(self, token: str, kind: Kind, value: str) -> None:
        """Encrypt `value` and store it under `token`; refuse a kind that must never be stored.

        The error names the kind only, never the value.

        `value` を暗号化し、`token` に対応づけて保存する。保存してはいけない種類は拒否する。

        エラーには種類だけを書き、値は決して書かない。
        """
        sealed = self._cipher.seal(token, kind, value)
        self._entries.setdefault(token, sealed)

    def reveal(self, token: str) -> str:
        """Decrypt and return the value stored under `token`. Raises KeyError if there is none.

        `token` に対応づけて保存した値を復号して返す。なければ KeyError を出す。
        """
        return self._cipher.open(token, self._entries[token])

    def __len__(self) -> int:
        """How many values are stored.

        保存している値の数。
        """
        return len(self._entries)

    def __contains__(self, token: str) -> bool:
        """Whether a value is stored under `token`.

        `token` に対応づけた値があるかどうか。
        """
        return token in self._entries

    def ciphertexts(self) -> bytes:
        """All stored entries joined, for tests that prove no clear value is in the vault's storage.

        保存しているエントリをすべてつないだもの。保管庫の中に平文がないことを示すテストが使う。
        """
        return b"".join(self._entries.values())
