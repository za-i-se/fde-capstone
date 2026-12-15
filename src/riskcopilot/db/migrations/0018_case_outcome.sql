-- A case is closed with an outcome: what the person who worked it found.
--
-- Until now a case could only be open, so nothing recorded whether its alerts were right. The
-- outcome is that record: `fraud` or `false_alarm`. The false positive rate is counted from it
-- (alerts of cases closed as a false alarm, among the alerts of all closed cases).
--
-- Rules, kept by the database and not only by the application:
--   - A case is closed only through the function close_case. The application role has no right
--     to change the status, the outcome or the closing columns itself.
--   - Only the person the case is assigned to closes it, only while it is open, only with an outcome.
--   - A closed case does not move: no column of it changes afterwards (the ring it belongs to
--     excepted, which correlation keeps up to date), and it is not deleted.
--   - Its alerts are closed with it. The customer's next alert opens a new case, because the rule
--     "one open case per customer" looks at open cases only.
--
-- ケースは、outcome（結果）を付けて閉じる。outcome は、担当した人が確かめた結果。
--
-- これまで、ケースは open のままだった。だから、アラートが正しかったかどうかは、どこにも記録されなかった。
-- outcome が、その記録になる: `fraud`（不正だった）か `false_alarm`（不正ではなかった）。
-- false positive rate は、ここから数える（閉じたケースのアラートのうち、false_alarm で閉じたケースのもの）。
--
-- 決まり。アプリだけでなく、データベースが守る:
--   - ケースを閉じられるのは、関数 close_case だけ。アプリ用の役割は、status も outcome も、閉じたことを
--     表す列も、自分では変えられない。
--   - 閉じられるのは、そのケースの担当者だけ。open のあいだだけ。outcome を付けたときだけ。
--   - 閉じたケースは動かない: そのあと、どの列も変わらない（属する fraud ring だけは別。correlation が
--     最新に保つ）。消されることもない。
--   - アラートも一緒に閉じる。その顧客の次のアラートは、新しいケースを開く。「顧客ごとに open のケースは
--     1つ」という決まりは、open のケースだけを見ているため。

ALTER TABLE cases ADD COLUMN outcome text CHECK (outcome IN ('fraud', 'false_alarm'));
ALTER TABLE cases ADD COLUMN closed_at timestamptz;
ALTER TABLE cases ADD COLUMN closed_by text REFERENCES users (user_id);
ALTER TABLE cases ADD CONSTRAINT cases_closed_with_outcome CHECK (
    (status = 'closed') = (outcome IS NOT NULL)
    AND (status = 'closed') = (closed_at IS NOT NULL)
    AND (status = 'closed') = (closed_by IS NOT NULL)
);
CREATE INDEX cases_closed_at_idx ON cases (closed_at) WHERE status = 'closed';

CREATE FUNCTION close_case(p_actor text, p_case_id bigint, p_outcome text, p_at timestamptz)
RETURNS TABLE (closed boolean, why text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    found   record;
    verdict text := '';
    held    integer;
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
    END IF;
    IF verdict <> '' THEN
        RETURN QUERY SELECT false, verdict;
        RETURN;
    END IF;

    UPDATE alerts SET status = 'closed' WHERE case_id = p_case_id;
    GET DIAGNOSTICS held = ROW_COUNT;
    UPDATE cases SET status = 'closed', outcome = p_outcome, closed_at = p_at, closed_by = p_actor
    WHERE case_id = p_case_id;
    PERFORM audit_append(
        p_actor, 'case_closed', 'done', 'case:' || p_case_id, NULL, '',
        jsonb_build_object('outcome', p_outcome, 'alerts', held)
    );
    RETURN QUERY SELECT true, ''::text;
END
$$;

-- A closed case does not move. The ring is the one column that may still change: correlation
-- merges and renames rings, and a closed case keeps pointing at the right one.
-- 閉じたケースは動かない。変わってよい列は ring だけ: correlation は fraud ring をまとめたり名前を変えたり
-- するので、閉じたケースも、正しい ring を指し続ける。
CREATE FUNCTION cases_closed_do_not_move() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'case % is closed and cannot be deleted', OLD.case_id;
    END IF;
    IF (to_jsonb(NEW) - 'ring_id') IS DISTINCT FROM (to_jsonb(OLD) - 'ring_id') THEN
        RAISE EXCEPTION 'case % is closed and cannot be changed', OLD.case_id;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER cases_closed_do_not_move BEFORE UPDATE OR DELETE ON cases
    FOR EACH ROW WHEN (OLD.status = 'closed') EXECUTE FUNCTION cases_closed_do_not_move();

REVOKE ALL ON FUNCTION close_case(text, bigint, text, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION close_case(text, bigint, text, timestamptz) TO {app_role};
