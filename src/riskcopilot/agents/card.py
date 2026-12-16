"""The dispute agent's Agent Card, and its signature.

The card says who the agent is, where to send work, what it can do (its skills) and how a caller
must authenticate. Anybody can serve a card with any name on it, so the card is signed: a JWS over
the card's canonical JSON (keys sorted, no spaces), with Ed25519. The caller holds only the public
key and sends nothing to a card whose signature does not check out, or whose address is not the
one it was told to use.

dispute のエージェントの Agent Card と、その署名。

カードは、エージェントが誰か、仕事の送り先、できること（skill）、呼ぶ側の認証のしかたを言う。カードは、
誰でも好きな名前で出せる。だから署名する: カードの正規の JSON（キーを並べ、空白なし）に対する、Ed25519 の
JWS。呼ぶ側は公開鍵だけを持ち、署名が合わないカードや、言われた住所と違う住所のカードには、何も送らない。
"""

import base64
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SKILL = "fraud_confirmed"
KEY_ID = "dispute-agent-1"


def _b64(raw: bytes) -> str:
    """URL-safe base64 without padding. / パディングなしの URL-safe base64。"""
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    """The bytes of URL-safe base64, with or without padding. / URL-safe base64 をバイト列に戻す。"""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def canonical(card: dict) -> bytes:
    """The card without its signatures, as the bytes that are signed.

    署名を除いたカードの、署名されるバイト列。
    """
    unsigned = {name: value for name, value in card.items() if name != "signatures"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def card_for(url: str) -> dict:
    """The dispute agent's card for the address it is reached at. Example: card_for("http://dispute-agent").

    到達できる住所に対する、dispute のエージェントのカード。
    """
    return {
        "name": "PaySentry dispute agent",
        "description": "Keeps the open disputes up to date with what the fraud side confirmed.",
        "url": f"{url.rstrip('/')}/a2a",
        "version": "1.0.0",
        "protocolVersion": "0.3.0",
        "preferredTransport": "JSONRPC",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["application/json"],
        "defaultOutputModes": ["application/json"],
        "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
        "security": [{"bearer": []}],
        "skills": [
            {
                "id": SKILL,
                "name": "A case was closed as fraud",
                "description": "Given a case closed as fraud and its transactions, records on each open "
                "dispute of those transactions that the fraud was confirmed, and what it means for it.",
                "tags": ["disputes", "fraud"],
                "inputModes": ["application/json"],
                "outputModes": ["application/json"],
            }
        ],
    }


def sign(card: dict, private_key: str) -> dict:
    """The card with its signature added. In: the private key in URL-safe base64 (32 bytes).

    署名を付けたカード。入力: URL-safe base64 の秘密鍵（32 バイト）。
    """
    key = Ed25519PrivateKey.from_private_bytes(_unb64(private_key))
    protected = _b64(json.dumps({"alg": "EdDSA", "kid": KEY_ID}, separators=(",", ":")).encode())
    signature = key.sign(f"{protected}.{_b64(canonical(card))}".encode())
    return {**card, "signatures": [{"protected": protected, "signature": _b64(signature)}]}


def verified(card: dict, public_key: str, expected_url: str) -> bool:
    """Whether the card was signed by the key that goes with `public_key`, offers the skill, and
    sends work to `expected_url`. A card changed after signing (another address, another skill) fails.

    カードが、`public_key` と組の鍵で署名され、skill を持ち、仕事を `expected_url` に送らせるものかどうか。
    署名のあとで変えたカード（別の住所、別の skill）は、通らない。
    """
    try:
        key = Ed25519PublicKey.from_public_bytes(_unb64(public_key))
        signed = card["signatures"][0]
        header = json.loads(_unb64(signed["protected"]))
        if header.get("alg") != "EdDSA":
            return False
        key.verify(_unb64(signed["signature"]), f"{signed['protected']}.{_b64(canonical(card))}".encode())
    except (InvalidSignature, KeyError, IndexError, ValueError, TypeError):
        return False
    skills = {skill.get("id") for skill in card.get("skills", [])}
    return card.get("url") == expected_url and SKILL in skills
