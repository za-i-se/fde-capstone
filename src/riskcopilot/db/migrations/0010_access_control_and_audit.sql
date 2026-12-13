-- Access control: users and roles, an append-only audit log with a hash chain, a gated way to
-- unmask, and restricted investigation notes.
--
-- 1. users, user_roles
--    Who exists and which roles each person holds (policy POL-006). A merchant user belongs to one
--    merchant. Roles are read from here at every check; nothing in the application remembers them.
--
-- 2. audit_log
--    One row for everything a person did or was refused: who, when, what, on what, how much, why,
--    and whether it was done or denied. Three things keep it trustworthy:
--      - Rows are written only by the function audit_append. The application role cannot INSERT.
--      - A trigger refuses UPDATE, DELETE and TRUNCATE, whoever asks.
--      - Each row holds the hash of the row before it and a hash of its own content. Changing or
--        removing a row breaks the chain, and audit_verify() says where.
--    Writers are serialised by an advisory lock, so the chain has no forks.
--    A refusal is recorded on a connection of its own, after the refused work was rolled back:
--    the work's transaction may itself hold that lock, and the record must not wait for it.
--
-- 3. unmask_vault_entry
--    The only way from the application to the vault. It decides whether the person may see the
--    value (policy POL-009), writes the audit row, and only then returns the encrypted value. The
--    application role still has no access to the vault table, so an unmask without an audit row
--    cannot happen. Values that were never stored (card numbers, device fingerprints, IP
--    addresses) cannot be unmasked by anyone.
--
-- 4. case_notes
--    Notes of fraud investigators on a case. They are restricted: search shows them only to roles
--    that may read them. chunks no longer references documents, because a chunk can now come from
--    a note; the indexer keeps the two in step.
--
-- アクセス制御: 利用者と役割、ハッシュの鎖つきの追記だけの監査ログ、門番つきのマスクの解除、制限つきの調査メモ。
--
-- 1. users、user_roles: 誰がいて、どの役割を持つか（ポリシー POL-006）。加盟店ユーザーは、1つの加盟店に属する。
--    役割は、検査のたびにここから読む。アプリの中では、役割を覚えておかない。
-- 2. audit_log: 人が行ったこと、断られたことのすべてを、1行ずつ残す: 誰が、いつ、何を、何に対して、いくら、なぜ、
--    実行されたか断られたか。信頼できるものにするために、3つのことをしている:
--      - 行を書けるのは、関数 audit_append だけ。アプリ用の役割は INSERT できない。
--      - trigger が、UPDATE・DELETE・TRUNCATE を、誰が頼んでも断る。
--      - 各行が、前の行のハッシュと、自分の中身のハッシュを持つ。行を変えたり抜いたりすると鎖が切れ、
--        audit_verify() がその場所を示す。
--    書き込みは advisory lock で1件ずつ順番にするので、鎖は枝分かれしない。
--    断ったことは、断られた作業を取り消したあとで、専用の接続で記録する: 作業のトランザクション自身が
--    そのロックを持っていることがあり、記録がそれを待ってはならないため。
-- 3. unmask_vault_entry: アプリから保管庫への、ただ1つの道。その人がその値を見てよいかを決め
--    （ポリシー POL-009）、監査ログに書き、そのあとで初めて、暗号化された値を返す。アプリ用の役割は、
--    保管庫の表には今も触れない。だから、監査ログのないマスクの解除は起きない。そもそも保存していない値
--    （カード番号、端末の指紋、IP アドレス）は、誰にも解除できない。
-- 4. case_notes: 不正の調査担当者がケースに付けるメモ。制限つき: 検索は、読んでよい役割にだけ見せる。
--    チャンクがメモからも作られるようになったので、chunks から documents への参照は外す。
--    2つをそろえるのは、索引を作る処理の役目。

CREATE TABLE users (
    user_id      text PRIMARY KEY,
    display_name text NOT NULL,
    merchant_id  text REFERENCES merchants (merchant_id),
    active       boolean NOT NULL DEFAULT true,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE user_roles (
    user_id    text NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    role       text NOT NULL CHECK (role IN (
        'support_agent', 'fraud_analyst', 'dispute_analyst', 'approver_l1', 'approver_l2',
        'merchant_user', 'administrator', 'compliance'
    )),
    granted_by text NOT NULL,
    granted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, role)
);

CREATE TABLE audit_log (
    entry_id      bigint PRIMARY KEY,
    occurred_at   timestamptz NOT NULL,
    actor         text NOT NULL,
    action        text NOT NULL,
    outcome       text NOT NULL CHECK (outcome IN ('done', 'denied')),
    resource      text NOT NULL DEFAULT '',
    amount        numeric(14, 2),
    reason        text NOT NULL DEFAULT '',
    detail        jsonb NOT NULL DEFAULT '{}',
    previous_hash text NOT NULL,
    entry_hash    text NOT NULL
);
CREATE INDEX audit_log_actor_idx ON audit_log (actor, occurred_at);

CREATE FUNCTION audit_entry_hash(
    p_previous text, p_id bigint, p_at timestamptz, p_actor text, p_action text, p_outcome text,
    p_resource text, p_amount numeric, p_reason text, p_detail jsonb
) RETURNS text LANGUAGE sql STABLE AS $$
    SELECT encode(sha256(convert_to(concat_ws(
        E'\x1f', p_previous, p_id::text,
        to_char(p_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'),
        p_actor, p_action, p_outcome, p_resource, coalesce(p_amount::text, ''), p_reason, p_detail::text
    ), 'UTF8')), 'hex')
$$;

CREATE FUNCTION audit_append(
    p_actor text, p_action text, p_outcome text, p_resource text DEFAULT '',
    p_amount numeric DEFAULT NULL, p_reason text DEFAULT '', p_detail jsonb DEFAULT '{}'
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    last_id   bigint;
    last_hash text;
    new_id    bigint;
    at_time   timestamptz := clock_timestamp();
    patience  text := current_setting('lock_timeout');
BEGIN
    -- The amount is hashed in the form in which it is stored (two decimal places).
    -- 金額は、保存される形（小数2桁）でハッシュにする。
    p_amount := round(p_amount, 2);
    -- One writer at a time, so that the chain has no forks. The lock is held until the writer's
    -- transaction ends. A writer that cannot get it within five seconds fails; what it was about
    -- to record then does not happen at all, which is the safe way to fail.
    -- 書き手は一度に1人。鎖が枝分かれしないようにするため。ロックは、書き手のトランザクションが終わるまで持つ。
    -- 5秒たっても取れない書き手は、失敗する。記録しようとしていたことは、まったく起きなかったことになる。
    -- それが、安全な側の失敗。
    PERFORM set_config('lock_timeout', '5s', true);
    PERFORM pg_advisory_xact_lock(hashtext('audit_log'));
    PERFORM set_config('lock_timeout', patience, true);
    SELECT entry_id, entry_hash INTO last_id, last_hash FROM audit_log ORDER BY entry_id DESC LIMIT 1;
    new_id := coalesce(last_id, 0) + 1;
    last_hash := coalesce(last_hash, 'genesis');
    INSERT INTO audit_log VALUES (
        new_id, at_time, p_actor, p_action, p_outcome, p_resource, p_amount, p_reason, p_detail, last_hash,
        audit_entry_hash(last_hash, new_id, at_time, p_actor, p_action, p_outcome, p_resource, p_amount,
                         p_reason, p_detail)
    );
    RETURN new_id;
END
$$;

-- The first entry whose links or content do not add up, or NULL when the whole chain holds.
-- つながりか中身が合わない最初の行。鎖がすべて合っていれば NULL。
CREATE FUNCTION audit_verify() RETURNS bigint LANGUAGE sql STABLE AS $$
    SELECT min(entry_id) FROM (
        SELECT entry_id, previous_hash, entry_hash,
               lag(entry_hash, 1, 'genesis') OVER (ORDER BY entry_id) AS expected_previous,
               lag(entry_id, 1, 0::bigint) OVER (ORDER BY entry_id) AS previous_id,
               audit_entry_hash(previous_hash, entry_id, occurred_at, actor, action, outcome, resource,
                                amount, reason, detail) AS recomputed
        FROM audit_log
    ) AS chain
    WHERE previous_hash <> expected_previous OR entry_hash <> recomputed OR entry_id <> previous_id + 1
$$;

CREATE FUNCTION audit_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP;
END
$$;
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_is_append_only();

ALTER TABLE cases ADD COLUMN assigned_to text REFERENCES users (user_id);

-- A case now carries work that people did on it (an assignee, notes). Scoring everything again
-- therefore keeps the cases and only counts their alerts anew: for a moment a case holds no alert,
-- and the first alert that comes back sets its times and its score afresh.
-- ケースは、人の作業（担当者、メモ）を持つようになった。だから、すべてを採点し直すときも、ケースは残し、
-- アラートだけを数え直す: 一時的に、ケースのアラートは 0 件になる。戻ってきた最初のアラートが、
-- 時刻とスコアを新しく入れ直す。
ALTER TABLE cases DROP CONSTRAINT cases_alerts_check;
ALTER TABLE cases ADD CONSTRAINT cases_alerts_check CHECK (alerts >= 0);

CREATE TABLE case_notes (
    note_id    text PRIMARY KEY,
    case_id    bigint NOT NULL REFERENCES cases (case_id),
    author     text NOT NULL REFERENCES users (user_id),
    body       text NOT NULL CHECK (body <> ''),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX case_notes_case_idx ON case_notes (case_id);

ALTER TABLE chunks DROP CONSTRAINT chunks_doc_id_fkey;
ALTER TABLE chunks DROP CONSTRAINT chunks_kind_check;
ALTER TABLE chunks ADD CONSTRAINT chunks_kind_check
    CHECK (kind IN ('complaint', 'evidence', 'policy', 'case_note'));

CREATE FUNCTION unmask_vault_entry(
    p_actor text, p_token text, p_case_id bigint, p_reason text, p_channel text, p_review_after integer
) RETURNS TABLE (allowed boolean, why text, ciphertext bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    held_roles text[];
    stored     record;
    verdict    text := '';
    today      integer;
BEGIN
    SELECT coalesce(array_agg(r.role), '{}') INTO held_roles
    FROM user_roles r JOIN users u USING (user_id)
    WHERE u.user_id = p_actor AND u.active;
    SELECT e.kind, e.ciphertext INTO stored FROM vault.entries e WHERE e.token = p_token;

    IF p_channel <> 'console' THEN
        verdict := 'Unmasking is available in the risk console only.';
    ELSIF btrim(coalesce(p_reason, '')) = '' THEN
        verdict := 'A reason is required.';
    ELSIF stored.kind IS NULL THEN
        verdict := 'No clear value is stored for this token. It cannot be unmasked by anyone.';
    ELSIF 'approver_l2' = ANY (held_roles) THEN
        verdict := '';
    ELSIF held_roles && ARRAY['fraud_analyst', 'dispute_analyst']
          AND stored.kind IN ('EML', 'PHN', 'NAM')
          AND EXISTS (
              SELECT 1 FROM cases c JOIN transactions t ON t.customer_ref = c.customer_ref
              WHERE c.case_id = p_case_id AND c.assigned_to = p_actor
                AND p_token IN (t.name_token, t.email_token, t.phone_token)
          ) THEN
        verdict := '';
    ELSE
        verdict := 'This role may not unmask this value.';
    END IF;

    SELECT count(*) INTO today FROM audit_log
    WHERE actor = p_actor AND action = 'unmask' AND outcome = 'done'
      AND occurred_at >= date_trunc('day', now());
    PERFORM audit_append(
        p_actor, 'unmask', CASE WHEN verdict = '' THEN 'done' ELSE 'denied' END, p_token, NULL,
        coalesce(p_reason, ''),
        jsonb_build_object(
            'case_id', p_case_id, 'kind', coalesce(stored.kind, split_part(p_token, '_', 1)),
            'channel', p_channel, 'why', verdict,
            'review', verdict = '' AND today + 1 > p_review_after
        )
    );
    RETURN QUERY SELECT verdict = '', verdict, CASE WHEN verdict = '' THEN stored.ciphertext END;
END
$$;

-- Version of the instructions a draft was written with, so that a draft can be traced to its prompt.
-- 下書きが、どの版の指示で書かれたか。下書きから、そのプロンプトをたどれるようにする。
ALTER TABLE drafts ADD COLUMN prompt_version text NOT NULL DEFAULT '';

REVOKE ALL ON audit_log FROM PUBLIC;
REVOKE ALL ON FUNCTION audit_append(text, text, text, text, numeric, text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION unmask_vault_entry(text, text, bigint, text, text, integer) FROM PUBLIC;
GRANT SELECT ON audit_log TO {app_role};
GRANT EXECUTE ON FUNCTION audit_append(text, text, text, text, numeric, text, jsonb) TO {app_role};
GRANT EXECUTE ON FUNCTION unmask_vault_entry(text, text, bigint, text, text, integer) TO {app_role};
GRANT SELECT, INSERT, UPDATE ON users TO {app_role};
GRANT SELECT, INSERT, DELETE ON user_roles TO {app_role};
GRANT SELECT, INSERT ON case_notes TO {app_role};
GRANT UPDATE (assigned_to, opened_at) ON cases TO {app_role};
