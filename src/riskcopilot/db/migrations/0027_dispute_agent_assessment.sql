-- The dispute agent's own judgement, written with the model after a finding (ADR 0039).
-- A suggestion with its claims and sources, never a decision: the dispute's status is not changed.
-- dispute のエージェント自身の判断。記録のあとに、モデルを使って書く（ADR 0039）。
-- 主張と出典つきの提案で、決定ではない: dispute の状態は変えない。

ALTER TABLE dispute_findings ADD COLUMN assessment jsonb;
ALTER TABLE dispute_findings ADD COLUMN assessed_at timestamptz;

GRANT UPDATE (assessment, assessed_at) ON dispute_findings TO {app_role};
