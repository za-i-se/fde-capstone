-- Fraud rings found by correlation: the ring, what links it, who is in it, which transactions.
-- A ring's status belongs to the analysts; correlation updates the counts and never the status
-- (except to mark a ring that was absorbed by another one as merged).
-- 相関が見つけた不正グループ: グループ、それをつなぐもの、属する顧客、その取引。
-- グループの状態はアナリストのもの。相関は件数を更新するが、状態には触れない
-- （ほかのグループに吸収されたグループを merged にする場合を除く）。

CREATE TABLE rings (
    ring_id      text PRIMARY KEY,
    status       text NOT NULL DEFAULT 'suspected'
                 CHECK (status IN ('suspected', 'confirmed', 'dismissed', 'merged')),
    merged_into  text,
    customers    integer NOT NULL,
    transactions integer NOT NULL,
    alerts       integer NOT NULL,
    merchants    integer NOT NULL,
    first_seen   timestamptz NOT NULL,
    last_seen    timestamptz NOT NULL,
    -- What is handed to the copilot and the console instead of the transactions themselves:
    -- counts, times, link evidence. Tokens and numbers only.
    -- 取引そのものの代わりに、コパイロットと画面に渡すもの: 件数、時刻、つながりの証拠。
    -- トークンと数字だけ。
    summary      jsonb NOT NULL,
    detected_at  timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- The conspicuous links that hold a ring together (a device used by many, a receiving account
-- many paid, a burst of declines, look-alike contact details, a family of devices).
-- グループをつないでいる目立つつながり（多くの人が使った端末、多くの人が送金した口座、
-- 拒否の集中、似た連絡先、端末の系列）。
CREATE TABLE ring_links (
    ring_id   text NOT NULL REFERENCES rings (ring_id) ON DELETE CASCADE,
    kind      text NOT NULL,
    token     text NOT NULL,
    customers integer NOT NULL,
    detail    jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (ring_id, kind, token)
);

-- A customer belongs to at most one ring: rings are the connected groups.
-- 顧客が属するグループは、多くても1つ。グループは、つながったまとまりそのものなので。
CREATE TABLE ring_members (
    ring_id      text NOT NULL REFERENCES rings (ring_id) ON DELETE CASCADE,
    customer_ref text NOT NULL UNIQUE,
    PRIMARY KEY (ring_id, customer_ref)
);

CREATE TABLE ring_transactions (
    ring_id text NOT NULL REFERENCES rings (ring_id) ON DELETE CASCADE,
    txn_id  text NOT NULL UNIQUE REFERENCES transactions (txn_id),
    PRIMARY KEY (ring_id, txn_id)
);

-- The worker runs correlation. It may write rings and replace their links, members and
-- transactions; it may not delete a ring or change a status an analyst has set (enforced in code:
-- it only ever sets 'merged', and only on a ring that is still 'suspected').
-- ワーカーが相関を動かす。グループを書き、そのつながり・メンバー・取引を入れ替えられる。
-- グループを消すことはできない。アナリストが決めた状態を変えることもしない（コードで守る:
-- 設定するのは 'merged' だけで、それも、まだ 'suspected' のグループにだけ）。
GRANT SELECT, INSERT, UPDATE ON rings TO {app_role};
GRANT SELECT, INSERT, DELETE ON ring_links, ring_members, ring_transactions TO {app_role};
GRANT UPDATE (ring_id) ON cases TO {app_role};
