-- A schema of views for dashboards: counts, times and categories, and nothing that names a record.
--
-- A dashboard reads the database with a role of its own (created by riskcopilot.monitoring.reader,
-- because its password and its clock belong to the environment, not to a migration). That role is
-- given this schema and nothing else: not the tables behind the views, not the vault.
--
-- What a view may hold: when something happened, which kind it was, how many, how much.
-- What no view holds: a token, a customer or merchant, a transaction or dispute ID, a person,
-- any free text (a reason, a note, a letter, an error message, a file name).
-- A person appears only as a yes or no: "is the case assigned", "was it closed by a simulated analyst".
-- tests/monitoring checks the columns of every view against a list, and the rows against the
-- shapes of sensitive values.
--
-- The views run with the rights of their owner, which is how the reader gets counts out of tables
-- it cannot open.
--
-- ダッシュボード用の view の schema: 件数・時刻・区分だけ。記録を名指しするものは入れない。
--
-- ダッシュボードは、専用の役割でデータベースを読む（作るのは riskcopilot.monitoring.reader。パスワードと
-- 時計は、migration ではなく環境のものだから）。その役割に渡すのは、この schema だけ: view の裏の表も、
-- vault も渡さない。
--
-- view に入れてよいもの: いつ起きたか、どの種類か、何件か、いくらか。
-- どの view にも入れないもの: トークン、顧客や加盟店、取引や dispute の ID、人、自由な文章（理由、メモ、
-- 手紙、エラーの文、ファイル名）。
-- 人は、はい・いいえとしてだけ出る: 「ケースに担当がいるか」「模擬のアナリストが閉じたか」。
-- tests/monitoring が、すべての view の列を一覧と突き合わせ、行を機密の値の形と突き合わせる。
--
-- view は、持ち主の権限で動く。だから、読む側は、自分では開けない表から、件数を取り出せる。

CREATE SCHEMA metrics;
REVOKE ALL ON SCHEMA metrics FROM PUBLIC;

-- List prices of the models, in US dollars per million tokens, so that the dashboards and the
-- evaluation scripts turn tokens into money the same way (tests compare the two).
-- モデルの定価（100 万トークンあたりの US ドル）。ダッシュボードと評価のスクリプトが、同じやり方で
-- トークンを金額にするため（テストが、この2つを比べる）。
CREATE TABLE model_prices (
    model                  text PRIMARY KEY,
    usd_per_million_input  numeric NOT NULL CHECK (usd_per_million_input >= 0),
    usd_per_million_output numeric NOT NULL CHECK (usd_per_million_output >= 0),
    as_of                  date NOT NULL
);
INSERT INTO model_prices VALUES ('gpt-6-luna', 0.10, 0.50, DATE '2026-12-13');

-- "Now" for the dashboards. The demo data lives in November 2026, so the application runs on a
-- set clock (APP_NOW). The same time is kept in a table of one row, written when the reader role
-- is set up, and everything that depends on the time (deadlines, ages) reads it through the view.
-- With no time in the table it is the real time.
-- ダッシュボードにとっての「いま」。デモ用のデータは 2026 年 11 月のものなので、アプリは決めた時計
-- （APP_NOW）で動く。同じ時刻を、1行だけの表に持つ（読む役割を用意するときに書く）。時刻に頼るもの
-- （期限、経過時間）は、view を通してそれを読む。表に時刻がなければ、本当の時刻になる。
CREATE TABLE dashboard_clock (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    app_now  timestamptz
);
INSERT INTO dashboard_clock (app_now) VALUES (NULL);

CREATE VIEW metrics.clock AS
SELECT coalesce((SELECT app_now FROM dashboard_clock), now()) AS now;

CREATE VIEW metrics.alerts AS
SELECT a.raised_at, a.band, a.reason_codes, a.status,
       s.model_version, coalesce(s.rules_version, 'unrecorded') AS rules_version,
       c.status AS case_status, c.outcome, c.closed_at,
       coalesce(c.closed_by LIKE 'u-sim-analyst-%', false) AS simulated
FROM alerts a
JOIN scores s USING (txn_id)
LEFT JOIN cases c USING (case_id);

CREATE VIEW metrics.scores AS
SELECT scored_at, band, model_version, coalesce(rules_version, 'unrecorded') AS rules_version
FROM scores;

CREATE VIEW metrics.cases AS
SELECT status, opened_at, last_alert_at, closed_at, outcome, alerts, max_score,
       assigned_to IS NOT NULL AS assigned,
       ring_id IS NOT NULL AS in_ring,
       coalesce(closed_by LIKE 'u-sim-analyst-%', false) AS simulated
FROM cases;

CREATE VIEW metrics.rings AS
SELECT status, customers, transactions, alerts, merchants, first_seen, last_seen
FROM rings;

CREATE VIEW metrics.disputes AS
SELECT d.network, d.reason_code, coalesce(r.category, 'unknown') AS category, d.payment_method, d.status,
       d.received_at, d.due_at, d.responded_at, d.amount, d.currency,
       EXISTS (
           SELECT 1 FROM actions a
           WHERE a.action_type = 'representment' AND a.target = d.dispute_id
             AND a.status IN ('executed', 'verified')
       ) AS representment_sent
FROM disputes d
LEFT JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code;

-- The same rule as the work queue (riskcopilot.disputes.deadlines): an open dispute with no
-- response sent is overdue, due within 48 hours, or later.
-- 作業の待ち行列（riskcopilot.disputes.deadlines）と同じ決まり: 返答を送っていない open の dispute は、
-- 期限切れか、48 時間以内か、それより後。
CREATE VIEW metrics.deadlines AS
SELECT CASE WHEN d.due_at < k.now THEN 'overdue'
            WHEN d.due_at <= k.now + interval '48 hours' THEN 'due_soon'
            ELSE 'later' END AS bucket,
       count(*) AS disputes, sum(d.amount) AS amount
FROM metrics.disputes d CROSS JOIN metrics.clock k
WHERE d.status = 'open' AND NOT d.representment_sent
GROUP BY 1;

CREATE VIEW metrics.actions AS
SELECT action_type, status, required_approvals, requires_level2,
       proposed_at, decided_at, executed_at, verified_at, reversed_at
FROM actions;

CREATE VIEW metrics.llm_calls AS
SELECT c.called_at, c.purpose, c.model, c.outcome, c.input_tokens, c.output_tokens, c.seconds,
       c.input_tokens / 1e6 * p.usd_per_million_input
           + c.output_tokens / 1e6 * p.usd_per_million_output AS usd
FROM llm_calls c
LEFT JOIN model_prices p USING (model);

CREATE VIEW metrics.model_prices AS
SELECT model, usd_per_million_input, usd_per_million_output, as_of FROM model_prices;

CREATE VIEW metrics.transactions AS
SELECT ingested_at, channel, payment_method, txn_kind FROM transactions;

CREATE VIEW metrics.ingestion_runs AS
SELECT source, status, started_at, finished_at, records_read, inserted, updated, duplicates, rejected
FROM ingestion_runs;

CREATE VIEW metrics.rejected_records AS
SELECT r.source, r.started_at, x.error_kind
FROM rejected_records x
JOIN ingestion_runs r USING (run_id);

CREATE VIEW metrics.security_events AS
SELECT occurred_at, kind, source FROM security_events;

CREATE VIEW metrics.audit_outcomes AS
SELECT occurred_at, action, outcome FROM audit_log;

-- One row about the path from the stream to a stored score.
-- ストリームから、保存されたスコアまでの道についての1行。
CREATE VIEW metrics.pipeline AS
SELECT (SELECT max(ingested_at) FROM transactions) AS newest_stored,
       (SELECT max(scored_at) FROM scores) AS newest_scored,
       (SELECT count(*) FROM transactions) AS transactions,
       (SELECT count(*) FROM transactions t
         WHERE NOT EXISTS (SELECT 1 FROM scores s WHERE s.txn_id = t.txn_id)) AS unscored,
       (SELECT count(*) FROM ingestion_runs WHERE status = 'failed') AS failed_runs,
       (SELECT count(*) FROM ingestion_runs
         WHERE status = 'running' AND started_at < now() - interval '15 minutes') AS stuck_runs;
