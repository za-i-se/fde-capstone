-- The health check of a release, as a view, so that a dashboard and an alert rule can read it.
--
-- The rule is the one of riskcopilot.monitoring.releases (ADR 0029): of each release's newest
-- 2,000 scores, the share that raised an alert; the release that scored last is unhealthy when it
-- has scored at least 200 transactions and its share is twice that of the release before it, or
-- more (the share before is never taken as lower than 2%). A test holds the view and the Python
-- check side by side on the same data.
-- One row: the release that scored last. No row while nothing has been scored.
--
-- リリースの健康の検査を、view にする。ダッシュボードと alert rule が読めるようにするため。
--
-- 決まりは、riskcopilot.monitoring.releases のもの（ADR 0029）: リリースごとに、新しいほうから
-- 2,000 件のスコアのうち、アラートになった割合を出す。最後に採点したリリースは、200 件以上を採点していて、
-- 割合が前のリリースの 2 倍以上なら、異常（前の割合は、2% より低いとは見なさない）。
-- テストが、同じデータの上で、view と Python の検査を並べて比べる。
-- 行は1つ: 最後に採点したリリース。何も採点していないあいだは、行がない。

CREATE VIEW metrics.release_health AS
WITH numbered AS (
    SELECT model_version, coalesce(rules_version, 'unrecorded') AS rules_version, band, scored_at,
           row_number() OVER (PARTITION BY model_version, coalesce(rules_version, 'unrecorded')
                              ORDER BY scored_at DESC, txn_id) AS place
    FROM scores
),
shares AS (
    SELECT model_version, rules_version, count(*) AS scored,
           round(count(*) FILTER (WHERE band <> 'none')::numeric / count(*), 4) AS share,
           max(scored_at) AS last_at,
           row_number() OVER (ORDER BY max(scored_at) DESC) AS recency
    FROM numbered
    WHERE place <= 2000
    GROUP BY model_version, rules_version
)
SELECT newest.model_version, newest.rules_version, newest.scored, newest.share, newest.last_at,
       before.share AS share_before,
       -- With no release before, there is nothing to compare with: healthy. (greatest() skips a
       -- missing value, so the comparison must not be reached then.)
       -- 前のリリースがなければ、比べる相手がない: 健康。（greatest() は、ない値を飛ばすので、
       -- そのときは比較まで進ませない。）
       before.share IS NOT NULL
           AND newest.scored >= 200
           AND newest.share >= 2.0 * greatest(before.share, 0.02) AS unhealthy
FROM shares newest
LEFT JOIN shares before ON before.recency = 2
WHERE newest.recency = 1;
