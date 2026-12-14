-- One analyst role in place of two.
--
-- The brief speaks of "analysts" as one group that works alerts, rings and disputes alike. The
-- two roles fraud_analyst and dispute_analyst become the one role `analyst`, which holds what
-- both held (see riskcopilot.access.roles). A person who held either, or both, holds `analyst`
-- afterwards, and each change is an audit row.
--
-- 1. user_roles: the check on the role names, and the rows themselves.
-- 2. unmask_vault_entry: the rule "an analyst, on a case assigned to them, the customer's contact
--    details" now names the one role. Nothing else in the function changes.
--
-- アナリストの役割を、2つから1つにする。
--
-- 課題文は「アナリスト」を、アラートも不正グループも異議も扱う、1つの集団として書いている。
-- fraud_analyst と dispute_analyst の2つの役割を、1つの役割 `analyst` にする。権限は、2つが持っていたものを
-- 合わせたもの（riskcopilot.access.roles を参照）。どちらか、または両方を持っていた人は、このあと `analyst` を
-- 持つ。変更は、1人ごとに監査ログの行になる。
--
-- 1. user_roles: 役割の名前の制約と、行そのもの。
-- 2. unmask_vault_entry: 「アナリストは、自分が担当するケースの顧客の連絡先を」という決まりが、1つの役割を
--    指すようになる。関数のほかの部分は変えない。

ALTER TABLE user_roles DROP CONSTRAINT user_roles_role_check;

SELECT audit_append(
    'migration:0014', 'role_renamed', 'done', 'user:' || user_id, NULL,
    'The roles fraud_analyst and dispute_analyst became the one role analyst.',
    jsonb_build_object('from', role, 'to', 'analyst')
)
FROM user_roles WHERE role IN ('fraud_analyst', 'dispute_analyst') ORDER BY user_id, role;

-- A person who held both keeps one row.
-- 両方を持っていた人は、1行になる。
DELETE FROM user_roles second USING user_roles first
WHERE second.user_id = first.user_id AND second.role = 'dispute_analyst' AND first.role = 'fraud_analyst';
UPDATE user_roles SET role = 'analyst' WHERE role IN ('fraud_analyst', 'dispute_analyst');

ALTER TABLE user_roles ADD CONSTRAINT user_roles_role_check CHECK (role IN (
    'support_agent', 'analyst', 'approver_l1', 'approver_l2', 'merchant_user', 'administrator', 'compliance'
));

CREATE OR REPLACE FUNCTION unmask_vault_entry(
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
    ELSIF 'analyst' = ANY (held_roles)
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
