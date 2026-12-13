-- Scores and alerts, written by the worker for every transaction it stores.
-- Every transaction gets a score, and a score cannot exist without at least one reason code:
-- the database itself refuses an empty list (FRD-02).
-- スコアとアラート。ワーカーが、保存した取引ごとに書く。
-- すべての取引にスコアが付く。理由コードが1つもないスコアは存在できない:
-- 空のリストは、データベース自身が拒否する（FRD-02）。

CREATE TABLE scores (
    txn_id        text PRIMARY KEY REFERENCES transactions (txn_id),
    score         double precision NOT NULL CHECK (score >= 0 AND score <= 1),
    band          text NOT NULL CHECK (band IN ('none', 'review', 'high')),
    reason_codes  text[] NOT NULL CHECK (cardinality(reason_codes) > 0),
    -- The probability of the model alone (NULL when only the rules were used).
    -- モデルだけの確率（ルールだけで採点したときは NULL）。
    model_score   double precision,
    model_version text NOT NULL,
    -- The features the score was computed from: counts and flags, no sensitive value.
    -- スコアの計算に使った特徴量。件数と目印だけで、機密の値は入らない。
    features      jsonb NOT NULL,
    scored_at     timestamptz NOT NULL DEFAULT now()
);

-- One alert per transaction whose score reaches the review threshold. `raised_at` is the time of
-- the transaction, so that "alerts of the last 30 minutes" means the last 30 minutes of traffic.
-- スコアが見直しのしきい値に届いた取引ごとに、アラートを1件。`raised_at` は取引の時刻。
-- 「直近 30 分のアラート」が、直近 30 分の取引のものを指すようにするため。
CREATE TABLE alerts (
    alert_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    txn_id       text NOT NULL UNIQUE REFERENCES transactions (txn_id),
    score        double precision NOT NULL,
    band         text NOT NULL CHECK (band IN ('review', 'high')),
    reason_codes text[] NOT NULL CHECK (cardinality(reason_codes) > 0),
    raised_at    timestamptz NOT NULL,
    status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_case', 'closed'))
);
CREATE INDEX alerts_raised_idx ON alerts (raised_at);

GRANT SELECT, INSERT ON scores, alerts TO {app_role};
