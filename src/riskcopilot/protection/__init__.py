"""Protection at the ingestion edge: tokens, the vault and the per-field rules.

Everything that reads a source passes each record through `Protector.protect` first. Only its
result may be stored, indexed, logged, put on the stream or sent to a model (design principle 1).

    protector = build_protector(get_settings())
    safe = protector.protect("transactions_csv", row).fields

取り込みの入口での保護: トークン、保管庫、項目ごとの規則。

ソースを読むものはすべて、最初に各レコードを `Protector.protect` に通す。保存、索引、ログ、
ストリーム、モデルへ流してよいのは、その結果だけ（設計の原則1）。
"""

import base64
from collections.abc import Sequence

from riskcopilot.config import Settings
from riskcopilot.protection.records import (
    RULES,
    ProtectedRecord,
    Protector,
    SecurityEvent,
    TextProtector,
    UnprotectedFieldError,
)
from riskcopilot.protection.tokens import VAULTED, Kind, Protected, Tokenizer
from riskcopilot.protection.vault import InMemoryVault, Vault

__all__ = [
    "RULES",
    "VAULTED",
    "InMemoryVault",
    "Kind",
    "Protected",
    "ProtectedRecord",
    "Protector",
    "SecurityEvent",
    "TextProtector",
    "Tokenizer",
    "UnprotectedFieldError",
    "Vault",
    "build_protector",
    "withhold_text",
]
TEXT_WITHHELD = "[text withheld: free-text protection is not available]"


def withhold_text(text: str, known: Sequence[tuple[Kind, str]]) -> str:
    """The safe default for free text: keep none of it.

    Free text can hold any sensitive value anywhere. Until the text protector of step 2b is
    plugged in, a text field is replaced by a fixed marker, so that nothing unprotected passes.

    自由な文章に対する安全な既定の動作: 何も残さない。

    自由な文章には、どんな機密の値がどこに入っているか分からない。ステップ 2b の部品をつなぐまでは、
    文章の項目を決まった目印に置き換え、保護されていないものが通らないようにする。
    """
    return TEXT_WITHHELD if text else text


def build_protector(
    settings: Settings, vault: Vault | None = None, protect_text: TextProtector = withhold_text
) -> Protector:
    """Create the protector from the keys in the settings.

    In: the settings (TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set), optionally a vault and a
    text protector. Out: a `Protector`. Raises RuntimeError when a key is missing: there is no
    default key, because a key everybody knows protects nothing.

    設定にある鍵から、保護の部品を作る。

    入力: 設定（TOKEN_HMAC_KEY と VAULT_ENC_KEY が必要）。保管庫と、文章を保護する部品は省略できる。
    出力: `Protector`。鍵がなければ RuntimeError を出す。既定の鍵は置かない。
    誰もが知っている鍵では、何も守れないため。
    """
    if settings.token_hmac_key is None or settings.vault_enc_key is None:
        raise RuntimeError("TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set (run `make setup`)")
    tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
    if vault is None:
        vault = InMemoryVault(base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value()))
    return Protector(tokenizer, vault, protect_text)
