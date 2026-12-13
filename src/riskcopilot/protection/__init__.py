"""Protection at the ingestion edge: tokens, the vault, the per-field rules and free text.

Everything that reads a source passes each record through `Protector.protect` first. Only its
result may be stored, indexed, logged, put on the stream or sent to a model (design principle 1).

    protector = build_protector(get_settings())
    safe = protector.protect("transactions_csv", row).fields

Importing this package does not load Presidio or a language model. The detector that needs them
lives in `riskcopilot.protection.presidio_detector` and is passed in by the ingestion process.

取り込みの入口での保護: トークン、保管庫、項目ごとの規則、自由な文章。

ソースを読むものはすべて、最初に各レコードを `Protector.protect` に通す。保存、索引、ログ、
ストリーム、モデルへ流してよいのは、その結果だけ（設計の原則1）。

このパッケージを import しても、Presidio や言語モデルは読み込まれない。それらを必要とする検出の部品は
`riskcopilot.protection.presidio_detector` にあり、取り込みのプロセスが渡す。
"""

import base64
from collections.abc import Sequence

from riskcopilot.config import Settings
from riskcopilot.protection.records import (
    RULES,
    ProtectedRecord,
    Protector,
    ProtectText,
    SecurityEvent,
    UnprotectedFieldError,
)
from riskcopilot.protection.text import Detector, Span, TextProtector, TextResult
from riskcopilot.protection.tokens import VAULTED, Kind, Protected, Tokenizer
from riskcopilot.protection.vault import InMemoryVault, Vault

__all__ = [
    "RULES",
    "VAULTED",
    "InMemoryVault",
    "Kind",
    "Protected",
    "Detector",
    "ProtectText",
    "ProtectedRecord",
    "Protector",
    "SecurityEvent",
    "Span",
    "TextProtector",
    "TextResult",
    "Tokenizer",
    "UnprotectedFieldError",
    "Vault",
    "build_protector",
    "withhold_text",
]
TEXT_WITHHELD = "[text withheld: free-text protection is not available]"


def withhold_text(text: str, known: Sequence[tuple[Kind, str]] = (), strict: bool = False) -> TextResult:
    """The fallback for free text: keep none of it.

    Used where no text protector is given. A text field is then replaced by a fixed marker, so
    that nothing unprotected passes: forgetting to configure text protection loses the text, it
    does not leak it.

    自由な文章に対する予備の動作: 何も残さない。

    文章を保護する部品が渡されなかったときに使う。文章の項目は決まった目印に置き換わり、
    保護されていないものは通らない。文章の保護の設定を忘れた場合、文章は失われるが、漏れはしない。
    """
    return TextResult(TEXT_WITHHELD if text else text)


def build_protector(
    settings: Settings, vault: Vault | None = None, detector: Detector | None = None
) -> Protector:
    """Create the protector from the keys in the settings.

    In: the settings (TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set), optionally a vault and a
    detector for names (see presidio_detector.py). Out: a `Protector` whose free text goes
    through `TextProtector`. Raises RuntimeError when a key is missing: there is no default key,
    because a key everybody knows protects nothing.

    設定にある鍵から、保護の部品を作る。

    入力: 設定（TOKEN_HMAC_KEY と VAULT_ENC_KEY が必要）。保管庫と、氏名の検出の部品
    （presidio_detector.py を参照）は省略できる。
    出力: 自由な文章を `TextProtector` に通す `Protector`。鍵がなければ RuntimeError を出す。
    既定の鍵は置かない。誰もが知っている鍵では、何も守れないため。
    """
    if settings.token_hmac_key is None or settings.vault_enc_key is None:
        raise RuntimeError("TOKEN_HMAC_KEY and VAULT_ENC_KEY must be set (run `make setup`)")
    tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
    if vault is None:
        vault = InMemoryVault(base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value()))
    return Protector(tokenizer, vault, TextProtector(tokenizer, vault, detector))
