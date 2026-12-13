-- Drafts of representments, and a record of every call to a language model.
--
-- `llm_calls` has one row per call that the gateway was asked to make, whether it was sent or
-- not: which model, for what, how many tokens, how long, and how it ended.
--   ok                    sent and answered
--   blocked_before_send   the last check found a shape of sensitive data in the prompt; nothing was sent
--   blocked_response      the answer held such a shape; it was thrown away
--   failed                no model configured, a timeout, an error or a refusal
-- The text of a prompt or an answer is never stored here (policy POL-011, POL-019).
--
-- `drafts` has one row per attempt to draft a representment for a dispute.
--   drafted                 written by the model; every claim kept was checked against its sources
--   degraded                the model could not be used; a fixed-form draft built by code
--   insufficient_evidence   a required document is missing; nothing was drafted and no model was called
-- A draft is never sent by the system. An analyst reviews it.
--
-- 反論の下書きと、言語モデルへの呼び出しすべての記録。
--
-- `llm_calls` は、窓口が頼まれた呼び出し1回につき1行。送ったかどうかにかかわらず残す:
-- どのモデルを、何のために、何トークン、何秒、どう終わったか。
--   ok                    送って、答えが返った
--   blocked_before_send   最後の検査が、プロンプトに機密のデータの形を見つけた。何も送っていない
--   blocked_response      答えにその形があった。答えは捨てた
--   failed                モデルの設定がない、時間切れ、エラー、拒否
-- プロンプトや答えの文章は、ここには決して保存しない（ポリシー POL-011、POL-019）。
--
-- `drafts` は、異議の反論を下書きしようとした1回につき1行。
--   drafted                 モデルが書いた。残した主張はすべて、出典と突き合わせて確かめた
--   degraded                モデルが使えなかった。コードが組み立てた、決まった型の下書き
--   insufficient_evidence   必要な文書が欠けている。下書きは作らず、モデルも呼んでいない
-- システムが下書きを送ることはない。アナリストが確認する。

CREATE TABLE llm_calls (
    call_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    called_at     timestamptz NOT NULL DEFAULT now(),
    purpose       text NOT NULL,
    subject_ref   text NOT NULL,
    model         text NOT NULL,
    outcome       text NOT NULL CHECK (outcome IN ('ok', 'blocked_before_send', 'blocked_response', 'failed')),
    input_tokens  integer NOT NULL DEFAULT 0,
    output_tokens integer NOT NULL DEFAULT 0,
    seconds       numeric(8, 3) NOT NULL DEFAULT 0,
    detail        text NOT NULL DEFAULT ''
);

CREATE TABLE drafts (
    draft_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispute_id       text NOT NULL REFERENCES disputes (dispute_id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    status           text NOT NULL CHECK (status IN ('drafted', 'degraded', 'insufficient_evidence')),
    letter           text NOT NULL DEFAULT '',
    claims           jsonb NOT NULL DEFAULT '[]',
    dropped_claims   jsonb NOT NULL DEFAULT '[]',
    missing_evidence text[] NOT NULL DEFAULT '{}',
    sources          text[] NOT NULL DEFAULT '{}',
    model            text NOT NULL DEFAULT '',
    notes            text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX drafts_dispute_idx ON drafts (dispute_id, created_at DESC);

GRANT SELECT, INSERT ON llm_calls, drafts TO {app_role};
