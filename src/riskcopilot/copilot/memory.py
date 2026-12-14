"""The copilot's memory: conversations that belong to one person, kept in the database.

A conversation is opened by its owner only; anyone else is refused like for a conversation that
does not exist, and the attempt is recorded. The model is given the last few exchanges of the
conversation, nothing older and nothing from other conversations.

What is stored passed the leakage check first: a user message that held a clear value is
replaced by a note that it was withheld.

コパイロットの記憶: 1人のものである会話を、データベースに置く。

会話を開けるのは、持ち主だけ。ほかの人には、存在しない会話と同じように断り、試みを記録する。
モデルに渡すのは、その会話の直近の数往復だけ。それより古いものも、ほかの会話のものも、渡さない。

保存するのは、漏えいの検査を通ったあとのもの: 平文の値を含んでいた利用者のメッセージは、
「保留した」という注記に置き換える。
"""

import uuid
from datetime import timedelta

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from riskcopilot.access.control import Access

HISTORY_EXCHANGES = 4
NOT_YOURS = "This conversation does not exist or is not yours."
WITHHELD = "[message withheld: it held card or personal data]"


def history(
    connection: psycopg.Connection, access: Access, user_id: str, conversation_id: str | uuid.UUID | None
) -> list[dict]:
    """The messages of a conversation, oldest first, for its owner. A new conversation has none.

    Raises `AccessDenied` (recorded) when the conversation is somebody else's or does not exist.

    会話のメッセージを、古い順に、持ち主に返す。新しい会話には、メッセージがない。
    他人の会話や、存在しない会話には、`AccessDenied`（記録される）。
    """
    if conversation_id is None:
        return []
    try:
        conversation_id = uuid.UUID(str(conversation_id))
    except ValueError:
        conversation_id = None
    owner = (
        None
        if conversation_id is None
        else connection.execute(
            "SELECT user_id FROM conversations WHERE conversation_id = %s", (conversation_id,)
        ).fetchone()
    )
    if owner is None or owner[0] != user_id:
        access.deny(connection, user_id, "open_conversation", f"conversation:{conversation_id}", NOT_YOURS)
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT role, content, status, detail, created_at FROM chat_messages "
            "WHERE conversation_id = %s ORDER BY message_id",
            (conversation_id,),
        ).fetchall()


def recent_exchanges(messages: list[dict]) -> list[dict]:
    """The last few exchanges of a conversation in the form the model is given.

    会話の直近の数往復を、モデルに渡す形にしたもの。
    """
    recent = messages[-2 * HISTORY_EXCHANGES :]
    return [{"role": message["role"], "content": message["content"]} for message in recent]


def remember(
    connection: psycopg.Connection,
    user_id: str,
    conversation_id: str | uuid.UUID | None,
    subject: str,
    question: str,
    answer: str,
    status: str,
    detail: dict,
) -> uuid.UUID:
    """Store one exchange; start the conversation if it is new. Out: the conversation's ID.

    The caller commits, and has checked before that the conversation is this person's.

    やり取りを1往復、保存する。新しい会話なら、会話を始める。出力: 会話の ID。
    確定は呼ぶ側。その会話がこの人のものであることは、呼ぶ側が先に確かめてある。
    """
    if conversation_id is None:
        conversation_id = uuid.uuid4()
        connection.execute(
            "INSERT INTO conversations (conversation_id, user_id, subject) VALUES (%s, %s, %s)",
            (conversation_id, user_id, subject),
        )
    else:
        conversation_id = uuid.UUID(str(conversation_id))
    connection.execute(
        "INSERT INTO chat_messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
        (conversation_id, question),
    )
    connection.execute(
        "INSERT INTO chat_messages (conversation_id, role, content, status, detail) "
        "VALUES (%s, 'assistant', %s, %s, %s)",
        (conversation_id, answer, status, Jsonb(detail)),
    )
    return conversation_id


def recent_questions(connection: psycopg.Connection, user_id: str, window: timedelta) -> int:
    """How many questions a person asked within the last `window`, over all their conversations.

    その人が、直近の `window` の間に尋ねた質問の数。その人のすべての会話について数える。
    """
    return connection.execute(
        "SELECT count(*) FROM chat_messages m JOIN conversations c USING (conversation_id) "
        "WHERE c.user_id = %s AND m.role = 'user' AND m.created_at > now() - %s",
        (user_id, window),
    ).fetchone()[0]
