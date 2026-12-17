-- What people do about a dispute whose evidence is missing or whose deadline is near or past
-- (policies POL-001 and POL-002), kept as steps on the dispute.
--
-- Until now the system found what was missing and refused to draft a letter without it. What
-- followed happened outside it: asking the merchant, the team lead's decision, the record of a
-- missed deadline. Three kinds of step record it:
--
--   evidence_requested  an analyst asked the merchant for the missing documents (POL-001)
--   decided             the team lead decided, with 48 hours or less left, to accept the
--                       chargeback or to contest it (POL-001, POL-002)
--   overdue_recorded    the team lead recorded why a deadline was missed, and the loss (POL-002)
--
-- Rules, kept by the database and not only by the application:
--   - A step is written only through the function record_dispute_step. The application role can
--     read the table and call the function; it cannot insert, change or delete a row.
--   - Who: an analyst asks for evidence; an approver (level 1 or 2) stands for the team lead and
--     decides and records. Roles are read at that moment.
--   - When: evidence is asked for while the dispute is open and its deadline has not passed, at
--     most once in 24 hours. A decision is made inside the escalation window only (48 hours or
--     less left, deadline not passed). An overdue record is made after the deadline, once, for a
--     dispute nobody answered; its loss is the dispute's own amount, copied here, never typed.
--   - A step never changes the dispute: its status follows the network's file, as before.
--   - Every step has its audit row in the same transaction. Steps cannot be changed or deleted.
--
-- 証拠が足りない dispute、期限が近い dispute、期限を過ぎた dispute について、人がすること
-- （ポリシー POL-001 と POL-002）を、dispute の上のステップとして残す。
--
-- これまで、システムは、足りないものを見つけ、それなしでは手紙を下書きしなかった。そのあとのことは、
-- システムの外で起きていた: 加盟店への依頼、チームリーダーの判断、過ぎた期限の記録。3 種類のステップが、
-- それを記録する:
--
--   evidence_requested  アナリストが、足りない文書を加盟店に依頼した（POL-001）
--   decided             期限まで 48 時間以内に、チームリーダーが、チャージバックを受け入れるか、
--                       反論するかを決めた（POL-001、POL-002）
--   overdue_recorded    チームリーダーが、期限を過ぎた理由と、損失を記録した（POL-002）
--
-- 決まり。アプリだけでなく、データベースが守る:
--   - ステップを書けるのは、関数 record_dispute_step だけ。アプリ用の役割は、表を読み、関数を呼べる。
--     行を挿入することも、変えることも、消すこともできない。
--   - 誰が: 証拠を依頼するのは、アナリスト。承認者（レベル 1 か 2）が、チームリーダーの役として、
--     判断と記録をする。役割は、その時点で読む。
--   - いつ: 証拠の依頼は、dispute が open で、期限を過ぎていないあいだ。24 時間に 1 回まで。判断は、
--     エスカレーションの時間の中でだけ（残り 48 時間以内で、期限を過ぎていない）。期限切れの記録は、
--     期限のあとに、誰も返答していない dispute について、1 回だけ。損失は、dispute 自身の金額を
--     ここで写す。人が打ち込むことはない。
--   - ステップは、dispute を変えない: 状態は、これまでどおり、ネットワークのファイルに従う。
--   - どのステップにも、同じトランザクションで、監査の行がある。ステップは、変更も削除もできない。

CREATE TABLE dispute_steps (
    step_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dispute_id text NOT NULL REFERENCES disputes (dispute_id),
    kind       text NOT NULL CHECK (kind IN ('evidence_requested', 'decided', 'overdue_recorded')),
    by_user    text NOT NULL REFERENCES users (user_id),
    at         timestamptz NOT NULL,
    detail     jsonb NOT NULL DEFAULT '{}',
    note       text NOT NULL DEFAULT '' CHECK (char_length(note) <= 300)
);
CREATE INDEX dispute_steps_dispute_idx ON dispute_steps (dispute_id, at);
-- A missed deadline is recorded once.
-- 過ぎた期限は、1 回だけ記録する。
CREATE UNIQUE INDEX dispute_steps_one_overdue_record ON dispute_steps (dispute_id) WHERE kind = 'overdue_recorded';

-- The escalation window of POL-002, in hours. A test keeps it equal to the application's number
-- (riskcopilot.disputes.deadlines.ESCALATION_HOURS) and to the policy's.
-- POL-002 のエスカレーションの時間（時間単位）。テストが、アプリの数字
-- （riskcopilot.disputes.deadlines.ESCALATION_HOURS）とも、ポリシーの数字とも、一致させる。
CREATE FUNCTION dispute_escalation_hours() RETURNS integer LANGUAGE sql IMMUTABLE AS $$ SELECT 48 $$;

CREATE FUNCTION record_dispute_step(
    p_actor text, p_dispute_id text, p_kind text, p_detail jsonb, p_note text, p_now timestamptz
) RETURNS TABLE (recorded boolean, why text, step bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    found    record;
    verdict  text := '';
    roles    text[];
    answered boolean;
    kept     jsonb := coalesce(p_detail, '{}'::jsonb);
    new_id   bigint;
BEGIN
    -- The row is locked, so that two requests about one dispute are judged one after the other.
    -- 行をロックする。1 つの dispute についての 2 つの依頼を、順に判定するため。
    SELECT d.status, d.due_at, d.amount, d.currency INTO found
    FROM disputes d WHERE d.dispute_id = p_dispute_id FOR UPDATE;
    SELECT coalesce(array_agg(r.role), '{}') INTO roles
    FROM user_roles r JOIN users u USING (user_id) WHERE r.user_id = p_actor AND u.active;
    -- A representment that was submitted is an answer, whatever the network's file says so far.
    -- 提出した representment は、返答。ネットワークのファイルが、まだ何と言っていても。
    answered := EXISTS (
        SELECT 1 FROM actions a
        WHERE a.action_type = 'representment' AND a.target = p_dispute_id AND a.status IN ('executed', 'verified')
    );

    IF found.status IS NULL THEN
        verdict := 'No such dispute.';
    ELSIF p_kind IS NULL OR p_kind NOT IN ('evidence_requested', 'decided', 'overdue_recorded') THEN
        verdict := 'Unknown kind of step.';
    ELSIF cardinality(roles) = 0 THEN
        verdict := 'This person is not active or holds no role.';
    ELSIF found.status <> 'open' OR answered THEN
        verdict := 'The dispute is no longer open for a response.';
    ELSIF p_kind = 'evidence_requested' THEN
        IF NOT ('analyst' = ANY (roles)) THEN
            verdict := 'Only an analyst asks the merchant for evidence.';
        ELSIF p_now >= found.due_at THEN
            verdict := 'The deadline has passed. The team lead records the reason and the loss.';
        ELSIF jsonb_typeof(kept -> 'kinds') IS DISTINCT FROM 'array' OR jsonb_array_length(kept -> 'kinds') = 0 THEN
            verdict := 'No evidence is missing for this dispute.';
        ELSIF EXISTS (
            SELECT 1 FROM dispute_steps s
            WHERE s.dispute_id = p_dispute_id AND s.kind = 'evidence_requested'
              AND s.at > p_now - interval '24 hours'
        ) THEN
            verdict := 'The merchant was already asked within the last 24 hours.';
        END IF;
        kept := jsonb_build_object('kinds', kept -> 'kinds');
    ELSIF NOT (roles && ARRAY['approver_l1', 'approver_l2']) THEN
        verdict := 'Only the team lead (an approver) decides on a dispute or records a missed deadline.';
    ELSIF p_kind = 'decided' THEN
        IF p_now >= found.due_at THEN
            verdict := 'The deadline has passed. Record the reason and the loss instead.';
        ELSIF p_now < found.due_at - make_interval(hours => dispute_escalation_hours()) THEN
            verdict := 'The dispute is not escalated yet: more than '
                || dispute_escalation_hours() || ' hours are left.';
        ELSIF coalesce(kept ->> 'decision', '') NOT IN ('accept', 'contest') THEN
            verdict := 'The decision must be accept or contest.';
        ELSIF btrim(coalesce(p_note, '')) = '' THEN
            verdict := 'A decision needs its reason.';
        END IF;
        kept := jsonb_build_object('decision', kept ->> 'decision');
    ELSE
        IF p_now < found.due_at THEN
            verdict := 'The deadline has not passed.';
        ELSIF coalesce(kept ->> 'reason', '') NOT IN (
            'evidence_missing', 'merchant_did_not_answer', 'missed_by_us', 'not_worth_contesting', 'other'
        ) THEN
            verdict := 'Choose the reason the deadline was missed.';
        ELSIF EXISTS (
            SELECT 1 FROM dispute_steps s WHERE s.dispute_id = p_dispute_id AND s.kind = 'overdue_recorded'
        ) THEN
            verdict := 'The reason and the loss are already recorded.';
        END IF;
        kept := jsonb_build_object('reason', kept ->> 'reason', 'loss', found.amount, 'currency', found.currency);
    END IF;

    IF verdict <> '' THEN
        RETURN QUERY SELECT false, verdict, NULL::bigint;
        RETURN;
    END IF;

    INSERT INTO dispute_steps (dispute_id, kind, by_user, at, detail, note)
    VALUES (p_dispute_id, p_kind, p_actor, p_now, kept, btrim(coalesce(p_note, '')))
    RETURNING step_id INTO new_id;
    PERFORM audit_append(
        p_actor, 'dispute_step', 'done', 'dispute:' || p_dispute_id,
        CASE WHEN p_kind = 'overdue_recorded' THEN found.amount END, '',
        jsonb_build_object('kind', p_kind, 'step', new_id) || kept
    );
    RETURN QUERY SELECT true, ''::text, new_id;
END
$$;

-- A step that was recorded stays as it is.
-- 記録したステップは、そのまま残る。
CREATE FUNCTION dispute_steps_do_not_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'a recorded dispute step cannot be changed or deleted';
END
$$;
CREATE TRIGGER dispute_steps_do_not_change BEFORE UPDATE OR DELETE ON dispute_steps
    FOR EACH ROW EXECUTE FUNCTION dispute_steps_do_not_change();
CREATE TRIGGER dispute_steps_no_truncate BEFORE TRUNCATE ON dispute_steps
    FOR EACH STATEMENT EXECUTE FUNCTION dispute_steps_do_not_change();

REVOKE ALL ON FUNCTION record_dispute_step(text, text, text, jsonb, text, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION record_dispute_step(text, text, text, jsonb, text, timestamptz) TO {app_role};
GRANT SELECT ON dispute_steps TO {app_role};
