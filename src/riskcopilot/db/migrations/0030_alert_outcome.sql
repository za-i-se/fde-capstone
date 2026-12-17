-- An alert gets an outcome of its own when its case is closed.
--
-- Until now the outcome was the case's alone (migration 0018), and every alert of the case was
-- counted with it. A case can hold payments that were fraud beside payments that were not, so
-- the person who closes a case as fraud can now set payments apart as not fraud.
--
--   - alerts.outcome: `fraud` or `false_alarm`, written by close_case and by nothing else (the
--     application role cannot update alerts). A case closed as a false alarm gives all its
--     alerts `false_alarm`. A case closed as fraud gives `fraud`, and `false_alarm` to the
--     payments set apart.
--   - Only alerts of that case can be set apart, only in a case closed as fraud, and at least
--     one alert stays fraud (otherwise the case is a false alarm).
--   - A case closed before this migration has no outcome on its alerts: they keep counting
--     with the outcome of their case.
--   - The two views that count judged alerts read the alert's own outcome first, so precision
--     and the false positive rate are counted by payment wherever they are shown.
--
-- alert は、ケースを閉じるときに、自分の outcome を持つ。
--
-- これまで、outcome はケースだけのもので（migration 0018）、ケースの alert はすべて、その outcome で
-- 数えていた。1つのケースに、不正だった支払いと、そうでなかった支払いが混ざることがある。そこで、
-- ケースを不正として閉じる人が、不正ではない支払いを分けられるようにする。
--
--   - alerts.outcome: `fraud` か `false_alarm`。書くのは close_case だけ（アプリ用の役割は、alerts を
--     更新できない）。誤検知として閉じたケースは、すべての alert が `false_alarm`。不正として閉じた
--     ケースは `fraud`、分けた支払いは `false_alarm`。
--   - 分けられるのは、そのケースの alert だけ。不正として閉じるときだけ。少なくとも1件は不正のまま
--     残す（残らないなら、そのケースは誤検知）。
--   - この migration より前に閉じたケースの alert は、outcome を持たない。これまでどおり、ケースの
--     outcome で数える。
--   - 判定済みの alert を数える2つの view は、まず alert 自身の outcome を読む。だから、precision と
--     false positive rate は、どこに出しても、支払いごとに数えたものになる。

ALTER TABLE alerts ADD COLUMN outcome text CHECK (outcome IN ('fraud', 'false_alarm'));

DROP FUNCTION close_case(text, bigint, text, timestamptz);

CREATE FUNCTION close_case(
    p_actor text, p_case_id bigint, p_outcome text, p_at timestamptz, p_not_fraud text[] DEFAULT '{}'
)
RETURNS TABLE (closed boolean, why text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    found     record;
    verdict   text := '';
    held      integer;
    apart     text[] := coalesce(p_not_fraud, '{}');
    set_apart integer := 0;
BEGIN
    -- The row is locked, so that two requests cannot both close the same case.
    -- 行をロックする。2つの依頼が、同じケースを両方とも閉じることがないようにするため。
    SELECT c.status, c.assigned_to INTO found FROM cases c WHERE c.case_id = p_case_id FOR UPDATE;

    IF found.status IS NULL THEN
        verdict := 'No such case.';
    ELSIF p_outcome IS NULL OR p_outcome NOT IN ('fraud', 'false_alarm') THEN
        verdict := 'The outcome must be fraud or false_alarm.';
    ELSIF found.status <> 'open' THEN
        verdict := 'The case is already closed.';
    ELSIF found.assigned_to IS DISTINCT FROM p_actor THEN
        verdict := 'Only the person the case is assigned to can close it.';
    ELSIF NOT EXISTS (SELECT 1 FROM users u WHERE u.user_id = p_actor AND u.active) THEN
        verdict := 'This person is not active.';
    ELSIF cardinality(apart) > 0 AND p_outcome <> 'fraud' THEN
        verdict := 'Payments are set apart as not fraud only in a case closed as fraud.';
    ELSIF EXISTS (
        SELECT 1 FROM unnest(apart) AS x (txn_id)
        WHERE NOT EXISTS (SELECT 1 FROM alerts a WHERE a.case_id = p_case_id AND a.txn_id = x.txn_id)
    ) THEN
        verdict := 'A payment set apart is not an alert of this case.';
    ELSIF cardinality(apart) > 0 AND NOT EXISTS (
        SELECT 1 FROM alerts a WHERE a.case_id = p_case_id AND a.txn_id <> ALL (apart)
    ) THEN
        verdict := 'No alert is left as fraud: close the case as a false alarm.';
    END IF;
    IF verdict <> '' THEN
        RETURN QUERY SELECT false, verdict;
        RETURN;
    END IF;

    UPDATE alerts SET status = 'closed',
        outcome = CASE WHEN txn_id = ANY (apart) THEN 'false_alarm' ELSE p_outcome END
    WHERE case_id = p_case_id;
    GET DIAGNOSTICS held = ROW_COUNT;
    IF p_outcome = 'fraud' THEN
        SELECT count(*) INTO set_apart FROM alerts a WHERE a.case_id = p_case_id AND a.outcome = 'false_alarm';
    END IF;
    UPDATE cases SET status = 'closed', outcome = p_outcome, closed_at = p_at, closed_by = p_actor
    WHERE case_id = p_case_id;
    -- The audit row says how many payments were set apart only when some were.
    -- 監査ログの行は、分けた支払いがあるときだけ、その件数を言う。
    PERFORM audit_append(
        p_actor, 'case_closed', 'done', 'case:' || p_case_id, NULL, '',
        jsonb_build_object('outcome', p_outcome, 'alerts', held)
        || CASE WHEN set_apart > 0 THEN jsonb_build_object('not_fraud', set_apart) ELSE '{}'::jsonb END
    );
    RETURN QUERY SELECT true, ''::text;
END
$$;

REVOKE ALL ON FUNCTION close_case(text, bigint, text, timestamptz, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION close_case(text, bigint, text, timestamptz, text[]) TO {app_role};

-- The same columns as before (migration 0019); the outcome is the alert's own, else its case's.
-- 列は、これまでと同じ（migration 0019）。outcome は、alert 自身のもの。なければ、ケースのもの。
CREATE OR REPLACE VIEW metrics.alerts AS
SELECT a.raised_at, a.band, a.reason_codes, a.status,
       s.model_version, coalesce(s.rules_version, 'unrecorded') AS rules_version,
       c.status AS case_status, coalesce(a.outcome, c.outcome) AS outcome, c.closed_at,
       coalesce(c.closed_by LIKE 'u-sim-analyst-%', false) AS simulated
FROM alerts a
JOIN scores s USING (txn_id)
LEFT JOIN cases c USING (case_id);

-- The same columns as before (migration 0022); an alert counts as fraud by its own outcome.
-- 列は、これまでと同じ（migration 0022）。alert が不正かどうかは、alert 自身の outcome で数える。
CREATE OR REPLACE VIEW metrics.model_quality_by_week AS
WITH raised AS (
    SELECT date_trunc('week', a.raised_at) AS week,
           count(*) AS alerts,
           count(*) FILTER (WHERE c.status = 'closed') AS judged_alerts,
           count(*) FILTER (WHERE coalesce(a.outcome, c.outcome) = 'fraud') AS fraud_alerts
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
