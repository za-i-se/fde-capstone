-- The fraud model's quality week by week, counted from what happened after it scored.
--
-- A model that passed the quality gate can still get worse while it runs, because the traffic
-- changes and the model does not. Two things tell, each with a delay:
--   precision  of the alerts raised in a week whose case a person has closed, the share closed
--              as fraud. Known within days, as analysts close cases.
--   recall     of the fraud that was confirmed by a chargeback (a dispute of the category
--              fraud_unauthorised that was lost: the network agreed it was fraud), the share that
--              had raised an alert. Known within weeks, as disputes are decided.
-- A third tells at once, without any outcome: how the scores are spread. If a week's scores are
-- spread differently from the weeks the limits were set on, the inputs have moved.
--
-- The limits are the quality gate's own (riskcopilot/release/gates.py): precision 0.40, recall
-- 0.80. A week is judged only when enough of it is known: 100 judged alerts, 100 confirmed frauds.
-- A test holds these numbers against the gate's.
--
-- 不正モデルの品質を、週ごとに。モデルが採点したあとに起きたことから数える。
--
-- 品質ゲートを通ったモデルも、動いているあいだに悪くなることがある。取引は変わるが、モデルは変わらない
-- ため。それを教えてくれるものは2つあり、どちらも遅れて分かる:
--   precision  その週に出た alert のうち、人がケースを閉じたものについて、fraud として閉じた割合。
--              アナリストがケースを閉じるにつれて、数日で分かる。
--   recall     チャージバックで不正と確定したもの（区分が fraud_unauthorised で、負けた dispute。
--              つまり、ネットワークが不正と認めたもの）のうち、alert が出ていた割合。
--              dispute が決着するにつれて、数週間で分かる。
-- 3つ目は、結果を待たずに、すぐ分かる: スコアの散らばり方。ある週のスコアの散らばり方が、しきい値を
-- 決めた週と違っていれば、入力が動いたということ。
--
-- 限度は、品質ゲートのもの（riskcopilot/release/gates.py）: precision 0.40、recall 0.80。
-- 週は、十分に分かってから判断する: 判断済みの alert が 100 件、確定した不正が 100 件。
-- テストが、この数字をゲートの数字と突き合わせる。

CREATE VIEW metrics.model_quality_by_week AS
WITH raised AS (
    SELECT date_trunc('week', a.raised_at) AS week,
           count(*) AS alerts,
           count(*) FILTER (WHERE c.status = 'closed') AS judged_alerts,
           count(*) FILTER (WHERE c.outcome = 'fraud') AS fraud_alerts
    FROM alerts a
    LEFT JOIN cases c USING (case_id)
    GROUP BY 1
),
confirmed AS (
    SELECT date_trunc('week', t.occurred_at) AS week,
           count(*) AS confirmed_fraud,
           count(a.txn_id) AS confirmed_fraud_alerted
    FROM disputes d
    JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code
    JOIN transactions t ON t.txn_id = d.txn_id
    LEFT JOIN alerts a ON a.txn_id = d.txn_id
    WHERE r.category = 'fraud_unauthorised' AND d.status = 'lost'
    GROUP BY 1
)
SELECT week,
       coalesce(raised.alerts, 0) AS alerts,
       coalesce(raised.judged_alerts, 0) AS judged_alerts,
       coalesce(raised.fraud_alerts, 0) AS fraud_alerts,
       round(raised.fraud_alerts::numeric / nullif(raised.judged_alerts, 0), 4) AS alert_precision,
       coalesce(confirmed.confirmed_fraud, 0) AS confirmed_fraud,
       coalesce(confirmed.confirmed_fraud_alerted, 0) AS confirmed_fraud_alerted,
       round(confirmed.confirmed_fraud_alerted::numeric / nullif(confirmed.confirmed_fraud, 0), 4) AS chargeback_recall
FROM raised
FULL JOIN confirmed USING (week);

-- The two limits, asked of the newest weeks that can be judged. One row.
--   precision_below_floor  the two newest weeks with 100 judged alerts or more are both under 0.40
--   recall_below_floor     over the four newest weeks with a confirmed fraud, 100 or more of them
--                          are known and fewer than 0.80 of them had raised an alert
-- 2つの限度を、判断できるいちばん新しい週に当てる。行は1つ。
--   precision_below_floor  判断済みの alert が 100 件以上ある、新しいほうから2つの週が、どちらも 0.40 未満
--   recall_below_floor     確定した不正がある新しいほうから4つの週で、確定した不正が 100 件以上あり、
--                          そのうち alert が出ていたものが 0.80 未満
CREATE VIEW metrics.model_quality_floor AS
WITH judged AS (
    SELECT week, alert_precision, row_number() OVER (ORDER BY week DESC) AS recency
    FROM metrics.model_quality_by_week
    WHERE judged_alerts >= 100
),
month AS (
    SELECT sum(confirmed_fraud) AS confirmed_fraud, sum(confirmed_fraud_alerted) AS alerted
    FROM (
        SELECT confirmed_fraud, confirmed_fraud_alerted
        FROM metrics.model_quality_by_week
        WHERE confirmed_fraud > 0
        ORDER BY week DESC
        LIMIT 4
    ) newest
)
SELECT (SELECT count(*) FROM judged WHERE recency <= 2) AS precision_weeks_judged,
       (SELECT min(alert_precision) FROM judged WHERE recency <= 2) AS precision_lowest,
       (SELECT max(alert_precision) FROM judged WHERE recency <= 2) AS precision_highest,
       coalesce((SELECT count(*) = 2 AND max(alert_precision) < 0.40 FROM judged WHERE recency <= 2), false)
           AS precision_below_floor,
       coalesce(month.confirmed_fraud, 0) AS recall_confirmed_fraud,
       round(month.alerted::numeric / nullif(month.confirmed_fraud, 0), 4) AS recall,
       coalesce(month.confirmed_fraud >= 100 AND month.alerted::numeric / month.confirmed_fraud < 0.80, false)
           AS recall_below_floor
FROM month;

-- How the scores of each week are spread over ten equal steps from 0 to 1, by the week of the
-- transaction. The drift check compares a week's spread with that of the first weeks.
-- 週ごとに、スコアが 0〜1 を 10 等分した区間にどう散らばっているか。週は、取引の週。
-- ドリフトの検査が、ある週の散らばり方を、最初の週のものと比べる。
CREATE VIEW metrics.scores_by_week_and_step AS
SELECT date_trunc('week', t.occurred_at) AS week,
       least(width_bucket(s.score, 0, 1, 10), 10) AS step,
       count(*) AS scores
FROM scores s
JOIN transactions t USING (txn_id)
GROUP BY 1, 2;

GRANT SELECT ON metrics.model_quality_by_week, metrics.model_quality_floor, metrics.scores_by_week_and_step
    TO {app_role};
