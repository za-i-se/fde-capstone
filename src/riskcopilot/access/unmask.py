"""Unmasking: showing the clear value behind a token to a person who is entitled to see it.

    person --> unmask() --> database function unmask_vault_entry --> audit row --> encrypted value
                                                                                       |
                                              decrypted here with the vault key  <-----+

The decision is made and recorded inside the database (migration 0010): the function checks the
role, the case and the reason, writes the audit row, and only then hands out the encrypted value.
The application role cannot read the vault in any other way. So there is no unmask without an
audit row, and a refused attempt is an audit row too.

Who may (policy POL-009): a level 2 approver, any stored value; a fraud or dispute analyst, the
name, email address or phone number of the customer of a case assigned to them; nobody else.
A card number, a device fingerprint and an IP address cannot be unmasked by anyone: their clear
values were never stored.

The clear value is returned to the caller and written nowhere: not to a log, not to the audit
log, not into the text of an exception.

マスクの解除: トークンの裏にある平文の値を、見る権限のある人に見せる。

判断と記録は、データベースの中で行う（migration 0010）: 関数が、役割・ケース・理由を確かめ、監査ログに
書き、そのあとで初めて、暗号化された値を渡す。アプリ用の役割は、ほかの方法では保管庫を読めない。
だから、監査ログのないマスクの解除は起きない。断られた試みも、監査ログの行になる。

できる人（ポリシー POL-009）: 承認者レベル2は、保存されている値すべて。不正アナリストと異議アナリストは、
自分が担当するケースの顧客の、氏名・メールアドレス・電話番号。ほかの人は、できない。
カード番号、端末の指紋、IP アドレスは、誰にも解除できない: 平文を保存していない。

平文の値は、呼んだ側に返すだけで、どこにも書かない: ログにも、監査ログにも、例外の文にも。
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import psycopg

from riskcopilot.access import audit
from riskcopilot.access.control import AccessDenied
from riskcopilot.protection.text import remaining_shapes
from riskcopilot.protection.vault import VaultCipher

# The clear value is shown for this long, and more unmasks a day than this are reviewed (policy POL-009).
# 平文の値を見せておく時間と、1日にこの回数を超えたら確認の対象になる回数（ポリシー POL-009）。
UNMASK_VISIBLE_MINUTES = 5
UNMASK_DAILY_REVIEW_COUNT = 20
CONSOLE = "console"


@dataclass(frozen=True)
class Unmasked:
    """A clear value and the moment until which it may stay on screen. Printing it does not show the value.

    平文の値と、画面に出しておいてよい期限。表示しても、値は出ない。
    """

    token: str
    value: str = field(repr=False)
    expires_at: datetime


def unmask(
    conninfo: str,
    vault_key: bytes,
    user_id: str,
    token: str,
    reason: str,
    case_id: int | None = None,
    channel: str = CONSOLE,
) -> Unmasked:
    """Show the clear value of a token to a person, or refuse. Either way an audit row is written.

    In: the application role's connection string, the vault key, who asks, the token, why, the
    case it is for, and where the request comes from (only the console may). Out: the value with
    its expiry. Raises `AccessDenied` with a sentence that can be shown to the person.

    トークンの平文の値を、その人に見せる。または、断る。どちらの場合も、監査ログに行が残る。

    入力: アプリ用の役割の接続の文字列、保管庫の鍵、誰が頼んだか、トークン、理由、どのケースのためか、
    依頼がどこから来たか（コンソールだけが許される）。出力: 値と、その期限。
    断るときは、本人に見せてよい文を持った `AccessDenied` を出す。
    """
    if remaining_shapes(reason):
        why = "Write the reason without personal or card data."
        audit.append_committed(conninfo, user_id, "unmask", audit.DENIED, resource=token, detail={"why": why})
        raise AccessDenied(why)
    with psycopg.connect(conninfo) as connection:
        allowed, why, ciphertext = connection.execute(
            "SELECT allowed, why, ciphertext FROM unmask_vault_entry(%s, %s, %s, %s, %s, %s)",
            (user_id, token, case_id, reason, channel, UNMASK_DAILY_REVIEW_COUNT),
        ).fetchone()
    if not allowed:
        raise AccessDenied(why)
    value = VaultCipher(vault_key).open(token, bytes(ciphertext))
    return Unmasked(token, value, datetime.now(UTC) + timedelta(minutes=UNMASK_VISIBLE_MINUTES))
