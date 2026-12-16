-- Agent to agent (ADR 0039): the fraud side tells the dispute agent that a case was closed as fraud.
--
-- a2a_outbox      what the fraud side has to send. Written in the transaction that closes the case,
--                 so a closed case and its message are never one without the other; a sender sends
--                 it to the dispute agent and keeps trying while the agent is away.
-- dispute_findings what the dispute agent made of a message: for each open dispute of the case's
--                 transactions, that the fraud was confirmed, by which case, on whose word, and what
--                 it means for the dispute. Written once per dispute and case: a message sent twice
--                 changes nothing.
--
-- No personal data is in either: IDs of cases, transactions and disputes, a person's user ID, times.
--
-- エージェント同士（ADR 0039）: 不正の側が dispute のエージェントに、ケースが不正として閉じられたと伝える。
--
-- a2a_outbox       不正の側が送るもの。ケースを閉じるトランザクションの中で書く。だから、閉じたケースと、
--                  そのメッセージは、片方だけになることがない。送る係が dispute のエージェントに送り、
--                  エージェントが止まっているあいだは、送り直し続ける。
-- dispute_findings dispute のエージェントが、メッセージから作ったもの: ケースの取引の、開いている dispute ごとに、
--                  不正が確定したこと、どのケースで、誰の判断で、dispute にとって何を意味するか。dispute と
--                  ケースの組ごとに1回だけ書く: 同じメッセージが2回届いても、何も変わらない。
--
-- どちらにも個人データはない: ケース・取引・dispute の ID、人の利用者 ID、時刻だけ。

CREATE TABLE a2a_outbox (
    task_id      uuid PRIMARY KEY,
    case_id      bigint NOT NULL REFERENCES cases (case_id),
    skill        text NOT NULL CHECK (skill IN ('fraud_confirmed')),
    payload      jsonb NOT NULL,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'failed')),
    attempts     integer NOT NULL DEFAULT 0,
    last_error   text NOT NULL DEFAULT '',
    result       jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    sent_at      timestamptz
);
CREATE INDEX a2a_outbox_pending_idx ON a2a_outbox (created_at) WHERE status = 'pending';

CREATE TABLE dispute_findings (
    dispute_id   text NOT NULL REFERENCES disputes (dispute_id),
    case_id      bigint NOT NULL REFERENCES cases (case_id),
    kind         text NOT NULL CHECK (kind IN ('fraud_confirmed')),
    stated_by    text NOT NULL,
    stated_at    timestamptz NOT NULL,
    advice       text NOT NULL CHECK (advice IN ('do_not_contest', 'note')),
    task_id      uuid NOT NULL,
    recorded_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dispute_id, case_id, kind)
);

GRANT SELECT, INSERT, UPDATE ON a2a_outbox TO {app_role};
GRANT SELECT, INSERT ON dispute_findings TO {app_role};
