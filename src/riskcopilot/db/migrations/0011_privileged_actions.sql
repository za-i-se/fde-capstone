-- Privileged actions: payout holds, refunds, blocks and representment submissions that can only
-- move proposed -> approved -> executed -> verified, with rejected and reversed beside that line.
--
-- The rules of the approval workflow live here, in the database, so that no code path can go
-- around them. The application adds the access check by role and translates a refusal of the
-- database into an answer for the person and an audit row.
--
-- 1. approval_limits
--    The numbers of the policies (POL-003, POL-004) with a version. The latest row is in force.
--    A change of the numbers is a new row in a new migration; the application role only reads.
--    Every action records the version it was judged by.
--
-- 2. approval_requirement(type, amount, days, limits)
--    How many approvers an action needs and whether one must be level 2. One function, used for
--    every action.
--
-- 3. actions, action_approvals
--    Triggers decide, whoever writes:
--      - a new action is always 'proposed'; the approvals it needs and the version of the numbers
--        are set by the database, not taken from the caller;
--      - refunds to one purchase are added together, and the total cannot exceed the purchase;
--      - an approval comes from a person who holds an approver role at that moment, is not the
--        requester, and has not decided before; a high-impact action needs a level 2 approver;
--      - the status only moves along the line above; nothing else of an action ever changes;
--      - an action is 'reversed' only through a second, verified action that reverses it, and
--        that action needs the same approvals as the first.
--    The same triggers write the audit row and the case event of every step, in the same
--    transaction. A step without its record cannot happen.
--
-- 4. simulator.operations
--    Stands in for the payment systems outside. One row per action; the action's ID is the key,
--    so asking twice has one effect.
--
-- 特権操作: 支払いの保留、返金、ブロック、反論の提出。proposed → approved → executed → verified の順にしか
-- 進めない。その線の横に、rejected と reversed がある。
--
-- 承認ワークフローの決まりは、ここ、データベースの中に置く。どのコードの経路も、決まりを避けて通れないように
-- するため。アプリは、役割による権限の検査を足し、データベースが断ったことを、本人への答えと監査ログの行に直す。
--
-- 1. approval_limits: ポリシー（POL-003、POL-004）の数字と、その版。いちばん新しい行が有効。数字を変えるときは、
--    新しいマイグレーションで行を足す。アプリ用の役割は、読むだけ。どの操作も、判断に使った版を記録する。
-- 2. approval_requirement: 操作に承認者が何人要るか、1人はレベル2でなければならないか。すべての操作が、
--    この1つの関数を使う。
-- 3. actions、action_approvals: 誰が書いても、trigger が決める:
--      - 新しい操作は、必ず 'proposed'。必要な承認の数と、数字の版は、呼んだ側の値ではなく、データベースが入れる。
--      - 1つの購入への返金は合計し、合計は購入額を超えられない。
--      - 承認できるのは、その時点で承認者の役割を持ち、提案した本人ではなく、まだ判断していない人。
--        影響の大きい操作には、レベル2の承認者が要る。
--      - 状態は、上の線に沿ってしか動かない。操作の中身は、あとから何も変えられない。
--      - 'reversed' になるのは、その操作を取り消す2つ目の操作が verified になったときだけ。
--        取り消しの操作には、元の操作と同じ承認が要る。
--    同じ trigger が、各段階の監査ログの行とケースの記録を、同じトランザクションで書く。
--    記録のない段階は、起きない。
-- 4. simulator.operations: 外の決済システムの代わり。操作1件につき1行。操作の ID がキーなので、
--    2回頼んでも、効果は1つ。

CREATE TABLE approval_limits (
    version       text PRIMARY KEY,
    limits        jsonb NOT NULL,
    in_force_from timestamptz NOT NULL DEFAULT now()
);
INSERT INTO approval_limits (version, limits) VALUES ('approval-limits-1', '{
    "refund_no_approval_max": 5000,
    "refund_one_approver_max": 50000,
    "payout_hold_one_approver_max": 500000,
    "payout_hold_one_approver_days": 7,
    "payout_hold_max_days": 30,
    "representment_approval_min": 50000
}');

CREATE FUNCTION approval_limits_in_force() RETURNS approval_limits LANGUAGE sql STABLE AS $$
    SELECT * FROM approval_limits ORDER BY in_force_from DESC, version DESC LIMIT 1
$$;

-- For a refund, p_amount is the total refunded to the purchase, this refund included.
-- 返金では、p_amount は、その購入への返金の合計（この返金を含む）。
CREATE FUNCTION approval_requirement(p_type text, p_amount numeric, p_days integer, p_limits jsonb)
RETURNS TABLE (approvals integer, level2 boolean, basis text) LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    refund_free numeric := (p_limits->>'refund_no_approval_max')::numeric;
    refund_one  numeric := (p_limits->>'refund_one_approver_max')::numeric;
    hold_one    numeric := (p_limits->>'payout_hold_one_approver_max')::numeric;
    hold_days   integer := (p_limits->>'payout_hold_one_approver_days')::integer;
    repr_min    numeric := (p_limits->>'representment_approval_min')::numeric;
BEGIN
    IF p_type = 'refund' THEN
        IF p_amount <= refund_free THEN
            RETURN QUERY SELECT 0, false, format(
                'Refunds to this purchase total %s, not above %s: no approval (POL-003).', p_amount, refund_free);
        ELSIF p_amount <= refund_one THEN
            RETURN QUERY SELECT 1, false, format(
                'Refunds to this purchase total %s, above %s and not above %s: one approver (POL-003).',
                p_amount, refund_free, refund_one);
        ELSE
            RETURN QUERY SELECT 2, true, format(
                'Refunds to this purchase total %s, above %s: two approvers, one of them level 2 (POL-003).',
                p_amount, refund_one);
        END IF;
    ELSIF p_type = 'payout_hold' THEN
        IF p_amount <= hold_one AND p_days <= hold_days THEN
            RETURN QUERY SELECT 1, false, format(
                'A hold of %s for %s days, not above %s and %s days: one approver (POL-004).',
                p_amount, p_days, hold_one, hold_days);
        ELSE
            RETURN QUERY SELECT 2, true, format(
                'A hold of %s for %s days, above %s or longer than %s days: two approvers, one of them level 2 (POL-004).',
                p_amount, p_days, hold_one, hold_days);
        END IF;
    ELSIF p_type IN ('block_card', 'block_account') THEN
        RETURN QUERY SELECT 1, false, 'Blocking a card or an account: one approver (POL-005).'::text;
    ELSIF p_type = 'block_merchant' THEN
        RETURN QUERY SELECT 2, true, 'Blocking a merchant: two approvers, one of them level 2 (POL-005).'::text;
    ELSIF p_type = 'representment' THEN
        IF p_amount >= repr_min THEN
            RETURN QUERY SELECT 1, false, format(
                'A representment for a disputed amount of %s, at least %s: one approver.', p_amount, repr_min);
        ELSE
            RETURN QUERY SELECT 0, false, format(
                'A representment for a disputed amount of %s, below %s: no approval.', p_amount, repr_min);
        END IF;
    ELSE
        RAISE EXCEPTION 'Unknown action type %.', p_type;
    END IF;
END
$$;

CREATE TABLE actions (
    action_id          uuid PRIMARY KEY,
    action_type        text NOT NULL CHECK (action_type IN (
        'payout_hold', 'refund', 'block_card', 'block_account', 'block_merchant', 'representment'
    )),
    target             text NOT NULL CHECK (target <> ''),
    amount             numeric(14, 2) CHECK (amount > 0),
    days               integer CHECK (days > 0),
    reverses           uuid REFERENCES actions (action_id),
    requested_by       text NOT NULL REFERENCES users (user_id),
    approved_by        text[] NOT NULL DEFAULT '{}',
    status             text NOT NULL DEFAULT 'proposed' CHECK (status IN (
        'proposed', 'approved', 'rejected', 'executed', 'verified', 'reversed'
    )),
    reason             text NOT NULL CHECK (btrim(reason) <> ''),
    evidence           jsonb NOT NULL DEFAULT '[]',
    impact             jsonb NOT NULL DEFAULT '{}',
    rollback_plan      text NOT NULL CHECK (rollback_plan <> ''),
    required_approvals integer NOT NULL DEFAULT 0,
    requires_level2    boolean NOT NULL DEFAULT false,
    approval_basis     text NOT NULL DEFAULT '',
    policy_version     text NOT NULL DEFAULT '',
    idempotency_key    text NOT NULL,
    case_id            bigint REFERENCES cases (case_id),
    execution_ref      text,
    acted_by           text NOT NULL DEFAULT '',
    proposed_at        timestamptz NOT NULL DEFAULT now(),
    decided_at         timestamptz,
    executed_at        timestamptz,
    verified_at        timestamptz,
    reversed_at        timestamptz,
    CONSTRAINT actions_idempotency_key UNIQUE (idempotency_key)
);
CREATE INDEX actions_status_idx ON actions (status, proposed_at);
CREATE INDEX actions_target_idx ON actions (action_type, target);
-- One live hold, block or submission per target, and one live reversal per action.
-- 対象1つにつき、有効な保留・ブロック・提出は1つ。操作1つにつき、有効な取り消しは1つ。
CREATE UNIQUE INDEX actions_one_live_per_target ON actions (action_type, target)
    WHERE reverses IS NULL AND action_type <> 'refund'
      AND status IN ('proposed', 'approved', 'executed', 'verified');
CREATE UNIQUE INDEX actions_one_live_reversal ON actions (reverses)
    WHERE reverses IS NOT NULL AND status <> 'rejected';

CREATE TABLE action_approvals (
    action_id  uuid NOT NULL REFERENCES actions (action_id),
    approver   text NOT NULL REFERENCES users (user_id),
    decision   text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    level      integer NOT NULL DEFAULT 1 CHECK (level IN (1, 2)),
    comment    text NOT NULL DEFAULT '',
    decided_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT action_approvals_one_decision_each PRIMARY KEY (action_id, approver)
);

CREATE TABLE case_events (
    event_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id    bigint REFERENCES cases (case_id),
    subject    text NOT NULL,
    kind       text NOT NULL,
    action_id  uuid REFERENCES actions (action_id),
    actor      text NOT NULL,
    summary    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX case_events_case_idx ON case_events (case_id, event_id);
CREATE INDEX case_events_subject_idx ON case_events (subject, event_id);

-- What an action is about, in the form the console looks records up by. Example: merchant:M-20431.
-- 操作が何についてのものか。コンソールが記録を探すときの形で表す。例: merchant:M-20431。
CREATE FUNCTION action_subject(p_type text, p_target text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_type
        WHEN 'payout_hold' THEN 'merchant:'
        WHEN 'block_merchant' THEN 'merchant:'
        WHEN 'refund' THEN 'transaction:'
        WHEN 'block_card' THEN 'card:'
        WHEN 'block_account' THEN 'customer:'
        ELSE 'dispute:'
    END || p_target
$$;

CREATE FUNCTION actions_before_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    in_force approval_limits := approval_limits_in_force();
    original actions;
    need     record;
    purchase numeric;
    disputed numeric;
    refunded numeric;
    total    numeric;
BEGIN
    IF NEW.status <> 'proposed' THEN
        RAISE EXCEPTION 'An action starts as proposed.';
    END IF;
    NEW.approved_by := '{}';
    NEW.acted_by := NEW.requested_by;
    NEW.proposed_at := now();
    NEW.decided_at := NULL;
    NEW.executed_at := NULL;
    NEW.verified_at := NULL;
    NEW.reversed_at := NULL;
    NEW.execution_ref := NULL;
    NEW.policy_version := in_force.version;

    IF NEW.reverses IS NOT NULL THEN
        -- A reversal copies what it reverses and needs the same approvals (POL-003, POL-005).
        -- 取り消しは、元の操作の中身を写し、同じ承認を必要とする（POL-003、POL-005）。
        SELECT * INTO original FROM actions WHERE action_id = NEW.reverses FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'There is no action % to reverse.', NEW.reverses;
        ELSIF original.reverses IS NOT NULL THEN
            RAISE EXCEPTION 'A reversal cannot itself be reversed. Propose the action again instead.';
        ELSIF original.action_type = 'representment' THEN
            RAISE EXCEPTION 'A submitted representment cannot be withdrawn.';
        ELSIF original.status NOT IN ('executed', 'verified') THEN
            RAISE EXCEPTION 'The action is %; only an executed action can be reversed.', original.status;
        END IF;
        NEW.action_type := original.action_type;
        NEW.target := original.target;
        NEW.amount := original.amount;
        NEW.days := original.days;
        NEW.case_id := original.case_id;
        NEW.required_approvals := original.required_approvals;
        NEW.requires_level2 := original.requires_level2;
        NEW.approval_basis := 'A reversal follows the approval path of the action it reverses. '
            || original.approval_basis;
        RETURN NEW;
    END IF;

    total := NEW.amount;
    IF NEW.action_type = 'payout_hold' THEN
        IF NEW.amount IS NULL OR NEW.days IS NULL THEN
            RAISE EXCEPTION 'A payout hold states an amount and a number of days.';
        ELSIF NEW.days > (in_force.limits->>'payout_hold_max_days')::integer THEN
            RAISE EXCEPTION 'A payout hold lasts at most % days without a new request (POL-004).',
                in_force.limits->>'payout_hold_max_days';
        END IF;
    ELSIF NEW.action_type = 'refund' THEN
        NEW.days := NULL;
        IF NEW.amount IS NULL THEN
            RAISE EXCEPTION 'A refund states an amount.';
        END IF;
        -- Two requests for the same purchase are judged one after the other, never side by side.
        -- 同じ購入への2つの依頼は、並行ではなく、必ず順番に判断する。
        PERFORM pg_advisory_xact_lock(hashtext('refund:' || NEW.target));
        SELECT t.amount INTO purchase FROM transactions t
        WHERE t.txn_id = NEW.target AND t.txn_kind = 'purchase';
        IF purchase IS NULL THEN
            RAISE EXCEPTION 'A refund is issued against a purchase, and % is not one.', NEW.target;
        END IF;
        refunded := (
            SELECT coalesce(sum(t.amount), 0) FROM transactions t
            WHERE t.txn_kind = 'refund' AND t.refund_of = NEW.target
        ) + (
            SELECT coalesce(sum(a.amount), 0) FROM actions a
            WHERE a.action_type = 'refund' AND a.target = NEW.target AND a.reverses IS NULL
              AND a.status IN ('proposed', 'approved', 'executed', 'verified')
        );
        total := refunded + NEW.amount;
        IF total > purchase THEN
            RAISE EXCEPTION 'Refunds of % in total would be more than the purchase of % (POL-003).',
                total, purchase;
        END IF;
    ELSIF NEW.action_type = 'representment' THEN
        NEW.days := NULL;
        SELECT d.amount INTO disputed FROM disputes d WHERE d.dispute_id = NEW.target AND d.status = 'open';
        IF disputed IS NULL THEN
            RAISE EXCEPTION 'A representment answers an open dispute, and % is not one.', NEW.target;
        END IF;
        NEW.amount := disputed;
        total := disputed;
    ELSE
        NEW.amount := NULL;
        NEW.days := NULL;
    END IF;

    SELECT * INTO need FROM approval_requirement(NEW.action_type, total, NEW.days, in_force.limits);
    NEW.required_approvals := need.approvals;
    NEW.requires_level2 := need.level2;
    NEW.approval_basis := need.basis;
    RETURN NEW;
END
$$;

-- The audit row and the case event of one step of an action. Runs inside the step's transaction.
-- 操作の1つの段階について、監査ログの行とケースの記録を書く。その段階のトランザクションの中で動く。
CREATE FUNCTION actions_record_step() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    subject text := action_subject(NEW.action_type, NEW.target);
    name    text := CASE WHEN NEW.reverses IS NULL THEN NEW.action_type
                         ELSE 'reversal of ' || NEW.action_type END;
BEGIN
    PERFORM audit_append(
        NEW.acted_by, 'action_' || NEW.status, 'done', 'action:' || NEW.action_id, NEW.amount,
        CASE WHEN NEW.status = 'proposed' THEN NEW.reason ELSE '' END,
        jsonb_build_object(
            'action_type', NEW.action_type, 'target', NEW.target, 'days', NEW.days,
            'reverses', NEW.reverses, 'required_approvals', NEW.required_approvals,
            'requires_level2', NEW.requires_level2, 'approved_by', to_jsonb(NEW.approved_by),
            'policy_version', NEW.policy_version, 'execution_ref', NEW.execution_ref
        )
    );
    INSERT INTO case_events (case_id, subject, kind, action_id, actor, summary)
    VALUES (NEW.case_id, subject, 'action_' || NEW.status, NEW.action_id, NEW.acted_by,
            format('%s on %s: %s', name, NEW.target, NEW.status));
    -- A verified reversal is what turns the action it reverses into 'reversed'.
    -- 取り消しの操作が verified になったとき、元の操作が 'reversed' になる。
    IF NEW.reverses IS NOT NULL AND NEW.status = 'verified' THEN
        UPDATE actions SET status = 'reversed', acted_by = NEW.acted_by WHERE action_id = NEW.reverses;
    END IF;
    RETURN NULL;
END
$$;

CREATE FUNCTION actions_before_update() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    was_rejected boolean;
BEGIN
    IF (NEW.action_id, NEW.action_type, NEW.target, NEW.amount, NEW.days, NEW.reverses, NEW.requested_by,
        NEW.reason, NEW.evidence, NEW.impact, NEW.rollback_plan, NEW.required_approvals,
        NEW.requires_level2, NEW.approval_basis, NEW.policy_version, NEW.idempotency_key, NEW.case_id,
        NEW.proposed_at)
       IS DISTINCT FROM
       (OLD.action_id, OLD.action_type, OLD.target, OLD.amount, OLD.days, OLD.reverses, OLD.requested_by,
        OLD.reason, OLD.evidence, OLD.impact, OLD.rollback_plan, OLD.required_approvals,
        OLD.requires_level2, OLD.approval_basis, OLD.policy_version, OLD.idempotency_key, OLD.case_id,
        OLD.proposed_at) THEN
        RAISE EXCEPTION 'What an action says cannot be changed after it was proposed.';
    END IF;
    IF btrim(coalesce(NEW.acted_by, '')) = '' THEN
        RAISE EXCEPTION 'A step of an action names the person who takes it.';
    END IF;
    -- The approvers are read from the decisions on record, never taken from the caller.
    -- 承認者は、記録されている判断から読む。呼んだ側の値は使わない。
    NEW.approved_by := ARRAY(
        SELECT approver FROM action_approvals
        WHERE action_id = OLD.action_id AND decision = 'approved' ORDER BY decided_at, approver
    );
    was_rejected := EXISTS (
        SELECT 1 FROM action_approvals WHERE action_id = OLD.action_id AND decision = 'rejected'
    );
    NEW.decided_at := OLD.decided_at;
    NEW.executed_at := OLD.executed_at;
    NEW.verified_at := OLD.verified_at;
    NEW.reversed_at := OLD.reversed_at;

    IF OLD.status = 'proposed' AND NEW.status = 'approved' THEN
        IF was_rejected OR cardinality(NEW.approved_by) < OLD.required_approvals OR (
            OLD.requires_level2 AND NOT EXISTS (
                SELECT 1 FROM action_approvals
                WHERE action_id = OLD.action_id AND decision = 'approved' AND level = 2
            )
        ) THEN
            RAISE EXCEPTION 'The approvals this action needs are not complete.';
        END IF;
        NEW.decided_at := now();
    ELSIF OLD.status = 'proposed' AND NEW.status = 'rejected' THEN
        IF NOT was_rejected THEN
            RAISE EXCEPTION 'An action is rejected by the decision of an approver.';
        END IF;
        NEW.decided_at := now();
    ELSIF OLD.status = 'approved' AND NEW.status = 'executed' THEN
        IF NEW.execution_ref IS NULL THEN
            RAISE EXCEPTION 'An executed action carries the reference of its execution.';
        END IF;
        NEW.executed_at := now();
    ELSIF OLD.status = 'executed' AND NEW.status = 'verified' THEN
        NEW.verified_at := now();
    ELSIF OLD.status IN ('executed', 'verified') AND NEW.status = 'reversed' THEN
        IF NOT EXISTS (
            SELECT 1 FROM actions r WHERE r.reverses = OLD.action_id AND r.status = 'verified'
        ) THEN
            RAISE EXCEPTION 'An action is reversed through an approved and verified reversal.';
        END IF;
        NEW.reversed_at := now();
    ELSE
        RAISE EXCEPTION 'The action is %; it cannot become %.', OLD.status, NEW.status;
    END IF;
    IF NEW.status <> 'executed' AND NEW.execution_ref IS DISTINCT FROM OLD.execution_ref THEN
        RAISE EXCEPTION 'The reference of an execution is set when the action is executed, and only then.';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER actions_10_before_insert BEFORE INSERT ON actions
    FOR EACH ROW EXECUTE FUNCTION actions_before_insert();
CREATE TRIGGER actions_10_before_update BEFORE UPDATE ON actions
    FOR EACH ROW EXECUTE FUNCTION actions_before_update();
CREATE TRIGGER actions_20_record_step AFTER INSERT OR UPDATE ON actions
    FOR EACH ROW EXECUTE FUNCTION actions_record_step();

CREATE FUNCTION action_approvals_before_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    act        actions;
    held_roles text[];
BEGIN
    SELECT * INTO act FROM actions WHERE action_id = NEW.action_id FOR UPDATE;
    SELECT coalesce(array_agg(r.role), '{}') INTO held_roles
    FROM user_roles r JOIN users u USING (user_id)
    WHERE u.user_id = NEW.approver AND u.active;

    IF act.status <> 'proposed' THEN
        RAISE EXCEPTION 'The action is %; only a proposed action can be approved or rejected.', act.status;
    ELSIF NEW.approver = act.requested_by THEN
        RAISE EXCEPTION 'The person who requested an action cannot approve or reject it (POL-006).';
    ELSIF NOT held_roles && ARRAY['approver_l1', 'approver_l2'] THEN
        RAISE EXCEPTION 'Only a person with an approver role decides on an action.';
    ELSIF EXISTS (
        SELECT 1 FROM action_approvals WHERE action_id = NEW.action_id AND approver = NEW.approver
    ) THEN
        RAISE EXCEPTION 'This person has already decided on this action.';
    END IF;
    NEW.level := CASE WHEN 'approver_l2' = ANY (held_roles) THEN 2 ELSE 1 END;
    NEW.decided_at := clock_timestamp();
    -- Of the two approvers of a high-impact action, one may be level 1. A second level 1 approval
    -- would fill the place that is kept for level 2.
    -- 影響の大きい操作の承認者2人のうち、1人はレベル1でもよい。レベル1の2人目は、レベル2のために
    -- 空けてある席を埋めてしまうので、受け付けない。
    IF NEW.decision = 'approved' AND act.requires_level2 AND NEW.level = 1 AND EXISTS (
        SELECT 1 FROM action_approvals
        WHERE action_id = NEW.action_id AND decision = 'approved' AND level = 1
    ) THEN
        RAISE EXCEPTION 'The remaining approval of this action must come from a level 2 approver.';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION action_approvals_after_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    act      actions;
    approved integer;
    level2   boolean;
BEGIN
    SELECT * INTO act FROM actions WHERE action_id = NEW.action_id;
    PERFORM audit_append(
        NEW.approver, CASE NEW.decision WHEN 'approved' THEN 'approval_granted' ELSE 'approval_rejected' END,
        'done', 'action:' || NEW.action_id, act.amount, NEW.comment,
        jsonb_build_object('action_type', act.action_type, 'target', act.target, 'level', NEW.level)
    );
    IF NEW.decision = 'rejected' THEN
        UPDATE actions SET status = 'rejected', acted_by = NEW.approver WHERE action_id = NEW.action_id;
        RETURN NULL;
    END IF;
    SELECT count(*), coalesce(bool_or(level = 2), false) INTO approved, level2
    FROM action_approvals WHERE action_id = NEW.action_id AND decision = 'approved';
    IF approved >= act.required_approvals AND (level2 OR NOT act.requires_level2) THEN
        UPDATE actions SET status = 'approved', acted_by = NEW.approver WHERE action_id = NEW.action_id;
    END IF;
    RETURN NULL;
END
$$;

CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% keeps what was written: % is not allowed.', TG_TABLE_NAME, TG_OP;
END
$$;

CREATE TRIGGER action_approvals_10_before_insert BEFORE INSERT ON action_approvals
    FOR EACH ROW EXECUTE FUNCTION action_approvals_before_insert();
CREATE TRIGGER action_approvals_20_after_insert AFTER INSERT ON action_approvals
    FOR EACH ROW EXECUTE FUNCTION action_approvals_after_insert();
CREATE TRIGGER action_approvals_no_change BEFORE UPDATE OR DELETE ON action_approvals
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE TRIGGER actions_no_delete BEFORE DELETE ON actions
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE TRIGGER case_events_no_change BEFORE UPDATE OR DELETE ON case_events
    FOR EACH ROW EXECUTE FUNCTION refuse_change();

-- A step that failed (the outside system did not answer, or did something else than asked) is an
-- audit row too, beside 'done' and 'denied'.
-- 失敗した段階（外のシステムが答えなかった、頼んだことと違うことをした）も、監査ログの行にする。
-- 'done'、'denied' に並ぶ3つ目の結果。
ALTER TABLE audit_log DROP CONSTRAINT audit_log_outcome_check;
ALTER TABLE audit_log ADD CONSTRAINT audit_log_outcome_check CHECK (outcome IN ('done', 'denied', 'failed'));

CREATE SCHEMA simulator;
CREATE TABLE simulator.operations (
    action_id  uuid PRIMARY KEY,
    operation  text NOT NULL,
    target     text NOT NULL,
    amount     numeric(14, 2),
    days       integer,
    state      text NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'undone')),
    reference  text NOT NULL UNIQUE,
    undoes     uuid,
    applied_at timestamptz NOT NULL DEFAULT now(),
    undone_at  timestamptz
);
CREATE INDEX simulator_operations_target_idx ON simulator.operations (operation, target);

GRANT SELECT ON approval_limits TO {app_role};
GRANT SELECT, INSERT ON actions TO {app_role};
GRANT UPDATE (status, execution_ref, acted_by) ON actions TO {app_role};
GRANT SELECT, INSERT ON action_approvals TO {app_role};
GRANT SELECT, INSERT ON case_events TO {app_role};
GRANT USAGE ON SCHEMA simulator TO {app_role};
GRANT SELECT, INSERT, UPDATE ON simulator.operations TO {app_role};
