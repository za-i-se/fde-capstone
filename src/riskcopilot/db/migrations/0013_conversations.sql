-- The copilot's memory: conversations and their messages.
--
-- A conversation belongs to one person and, optionally, to one case or dispute (its subject).
-- Only its owner can open it; that is checked at every request, like everything else.
-- A message is stored after it passed the leakage check, so the table holds tokens and IDs and
-- no clear value. What the model said is kept as the statements that survived the check together
-- with the tool results they rest on, so that an answer can be traced afterwards.
--
-- コパイロットの記憶: 会話と、そのメッセージ。
--
-- 会話は、1人のもので、任意で、1つのケースか異議（対象）に属する。開けるのは持ち主だけで、
-- ほかのすべてと同じく、リクエストのたびに確かめる。メッセージは、漏えいの検査を通ったあとで保存する。
-- だから、この表にあるのはトークンと ID で、平文の値はない。モデルの答えは、検査を通った文と、
-- そのもとになった道具の結果を一緒に残す。あとから、答えをたどれるようにするため。

CREATE TABLE conversations (
    conversation_id uuid PRIMARY KEY,
    user_id         text NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    subject         text NOT NULL DEFAULT '',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_user_idx ON conversations (user_id, created_at DESC);

CREATE TABLE chat_messages (
    message_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations (conversation_id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    status          text NOT NULL DEFAULT 'answered',
    detail          jsonb NOT NULL DEFAULT '{}',
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chat_messages_conversation_idx ON chat_messages (conversation_id, message_id);

GRANT SELECT, INSERT ON conversations, chat_messages TO {app_role};
