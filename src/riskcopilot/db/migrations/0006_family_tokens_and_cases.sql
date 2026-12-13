-- Family tokens on transactions, and cases.
--
-- Family tokens are shared by look-alike values (devices whose fingerprints start alike, numbered
-- email addresses, consecutive phone numbers). Ring detection links customers through them.
--
-- A case groups the alerts of one customer. "One open case per customer" is a unique index, so
-- an alert that arrives twice, or two workers at once, cannot open a second case (NFR-17).
-- 取引の系列トークンと、ケース。
--
-- 系列トークンは、似た値（先頭が同じ端末の指紋、番号つきのメールアドレス、連番の電話番号）が共有する。
-- 不正グループの検出は、これを通じて顧客をつなぐ。
--
-- ケースは、1人の顧客のアラートをまとめる。「開いているケースは顧客ごとに1つ」は一意インデックスで
-- 守る。アラートが2回届いても、ワーカーが2つ同時に動いても、2つ目のケースは開けない（NFR-17）。

ALTER TABLE transactions
    ADD COLUMN device_family_token text,
    ADD COLUMN email_stem_token text,
    ADD COLUMN phone_block_token text;
CREATE INDEX transactions_device_family_idx ON transactions (device_family_token);
CREATE INDEX transactions_email_stem_idx ON transactions (email_stem_token);
CREATE INDEX transactions_phone_block_idx ON transactions (phone_block_token);
CREATE INDEX transactions_beneficiary_idx ON transactions (beneficiary_token);

CREATE TABLE cases (
    case_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_ref  text NOT NULL,
    status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    -- Times of the first and the latest alert (the time of their transactions).
    -- 最初と最後のアラートの時刻（その取引の時刻）。
    opened_at     timestamptz NOT NULL,
    last_alert_at timestamptz NOT NULL,
    alerts        integer NOT NULL CHECK (alerts > 0),
    max_score     double precision NOT NULL,
    -- The fraud ring this case belongs to, once correlation has found one (step 5b).
    -- このケースが属する不正グループ。相関が見つけたあとに入る（ステップ 5b）。
    ring_id       text
);
CREATE UNIQUE INDEX cases_one_open_per_customer ON cases (customer_ref) WHERE status = 'open';
CREATE INDEX cases_ring_idx ON cases (ring_id);

-- Every alert belongs to exactly one case. Alerts that exist already get their customer's case.
-- すべてのアラートは、ちょうど1つのケースに属する。すでにあるアラートには、その顧客のケースを与える。
ALTER TABLE alerts ADD COLUMN case_id bigint REFERENCES cases (case_id);
INSERT INTO cases (customer_ref, opened_at, last_alert_at, alerts, max_score)
SELECT t.customer_ref, min(a.raised_at), max(a.raised_at), count(*), max(a.score)
FROM alerts a JOIN transactions t USING (txn_id)
GROUP BY t.customer_ref;
UPDATE alerts a SET case_id = c.case_id
FROM transactions t, cases c
WHERE t.txn_id = a.txn_id AND c.customer_ref = t.customer_ref;
ALTER TABLE alerts ALTER COLUMN case_id SET NOT NULL;
CREATE INDEX alerts_case_idx ON alerts (case_id);

-- The worker opens cases and adds alerts to them. It cannot close or delete a case.
-- ワーカーは、ケースを開き、アラートを足す。ケースを閉じることも、消すこともできない。
GRANT SELECT, INSERT ON cases TO {app_role};
GRANT UPDATE (last_alert_at, alerts, max_score) ON cases TO {app_role};
