"""The shapes of what the API accepts. Anything else is refused before a route runs.

Every text has a length limit and every ID a pattern, so that a request cannot carry megabytes or
unexpected characters into the application. A refused request is answered with the names of the
fields that were wrong, never with the values that were sent.

API が受け付ける入力の形。これ以外は、ルートが動く前に断る。

文章にはすべて長さの上限を、ID にはすべて形の決まりを付ける。リクエストが、巨大なデータや想定外の文字を
アプリに持ち込めないようにするため。断るときは、誤っていた項目の名前だけを返し、送られた値は返さない。
"""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_:.\-]+$")]
Sentence = Annotated[str, StringConstraints(min_length=1, max_length=500, strip_whitespace=True)]
Token = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,3}_[a-z2-7]{16}$")]
ActionType = Literal[
    "payout_hold", "refund", "block_card", "block_account", "block_merchant", "representment"
]
Role = Literal[
    "support_agent", "analyst", "approver_l1", "approver_l2", "merchant_user", "administrator", "compliance"
]
Language = Literal["en", "ja"]


class Strict(BaseModel):
    """A request body in which unknown fields are an error.

    知らない項目があればエラーにする、リクエストの本文。
    """

    model_config = ConfigDict(extra="forbid")


class LoginIn(Strict):
    """User ID and password as typed. / 入力された、利用者 ID とパスワード。"""

    user_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class NoteIn(Strict):
    """The text of an investigation note. / 調査メモの文章。"""

    body: Annotated[str, StringConstraints(min_length=1, max_length=4000, strip_whitespace=True)]


class CloseIn(Strict):
    """What was found when a case is closed. / ケースを閉じるときの、確かめた結果。"""

    outcome: Literal["fraud", "false_alarm"]
    # Alerts of the case that were not fraud, by transaction ID; only with `fraud`.
    # ケースの alert のうち、不正ではなかったもの（取引 ID）。`fraud` のときだけ。
    not_fraud: list[Identifier] = Field(default_factory=list, max_length=500)


Note = Annotated[str, StringConstraints(max_length=300, strip_whitespace=True)]


class EvidenceRequestIn(Strict):
    """A short note for the merchant with the request for evidence (optional).

    証拠の依頼に添える、加盟店向けの短いメモ（任意）。
    """

    note: Note = ""


class DisputeDecisionIn(Strict):
    """The team lead's decision on an escalated dispute, with its reason.

    エスカレーションされた dispute についての、チームリーダーの判断と、その理由。
    """

    decision: Literal["accept", "contest"]
    reason: Annotated[str, StringConstraints(min_length=1, max_length=300, strip_whitespace=True)]


class OverdueIn(Strict):
    """Why a dispute's deadline was missed, and an optional note.

    dispute の期限を過ぎた理由と、任意のメモ。
    """

    reason: Literal[
        "evidence_missing", "merchant_did_not_answer", "missed_by_us", "not_worth_contesting", "other"
    ]
    note: Note = ""


class ProposeIn(Strict):
    """A proposal for a privileged action. / 特権操作の提案。"""

    action_type: ActionType
    target: Identifier
    reason: Sentence
    amount: Annotated[Decimal, Field(gt=0, le=Decimal("100000000000"), decimal_places=2)] | None = None
    days: Annotated[int, Field(ge=1, le=365)] | None = None
    evidence: Annotated[list[Identifier], Field(max_length=20)] = []
    case_id: Annotated[int, Field(ge=1)] | None = None


class DecideIn(Strict):
    """The comment of an approver; required when rejecting. / 承認者のコメント。却下のときは必須。"""

    comment: Annotated[str, StringConstraints(max_length=500, strip_whitespace=True)] = ""


class ReverseIn(Strict):
    """Why an executed action is to be taken back. / 実行済みの操作を、なぜ元に戻すのか。"""

    reason: Sentence


class ChatIn(Strict):
    """A message to the copilot, with the conversation it continues and what the conversation is about.

    コパイロットへのメッセージと、続ける会話、会話が何についてか。
    """

    message: Annotated[str, StringConstraints(min_length=1, max_length=2000, strip_whitespace=True)]
    conversation_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")] | None = None
    subject: Annotated[str, StringConstraints(max_length=64, pattern=r"^[A-Za-z0-9_:.\-]*$")] = ""
    language: Language = "en"


class UnmaskIn(Strict):
    """A request to see the clear value behind a token. / トークンの裏の平文の値を見る依頼。"""

    token: Token
    reason: Annotated[str, StringConstraints(min_length=1, max_length=300, strip_whitespace=True)]
    case_id: Annotated[int, Field(ge=1)] | None = None


class RoleIn(Strict):
    """The role an administrator gives to a person or takes away. / 管理者が、人に付ける・外す役割。"""

    role: Role


class LanguageIn(Strict):
    """The language a person chose for the console. / 利用者が選んだ、コンソールの言語。"""

    language: Language
