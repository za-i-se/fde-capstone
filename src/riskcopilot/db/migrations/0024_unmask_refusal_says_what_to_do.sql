-- A refused unmask says what would make it possible, where something would.
--
-- An analyst who pressed "Show" on a case not assigned to them was told "This role may not unmask
-- this value", which reads as if analysts could never see it. The rule is unchanged: an analyst
-- sees the name, email or phone number of the customer of a case assigned to them; a level 2
-- approver sees any value. Only the sentence of two refusals changes.
--
-- 断ったマスクの解除で、何をすれば見られるかがあるときは、それを言う。
--
-- 担当していないケースで「Show」を押したアナリストには、「この役割は、この値のマスクを解除できない」と出ていた。
-- これでは、アナリストにはいつまでも見られないように読める。決まりは変えない: アナリストは、自分が担当する
-- ケースの顧客の氏名・メール・電話番号を見られる。承認者レベル2は、どの値も見られる。変えるのは、2つの断りの文だけ。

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
    ELSIF 'analyst' = ANY (held_roles) AND stored.kind IN ('EML', 'PHN', 'NAM') THEN
        verdict := 'An analyst sees the contact details of a customer on a case assigned to them only. '
                   'Take the case first, then show the value.';
    ELSIF 'analyst' = ANY (held_roles) THEN
        verdict := 'An analyst may see a customer''s name, email or phone number only. '
                   'Other values are shown to a level 2 approver.';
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
