-- Every score says which rules made it, next to the model version it already carried.
--
-- A release is code, model and rules. A score that names only its model cannot be traced to a
-- release that changed a rule and left the model alone, and those are the scores to find and to
-- compute again after such a release is rolled back (docs/adr/0029).
-- Rows scored before this migration keep NULL: the rules of that time were not recorded.
--
-- スコアの行に、どのルールで採点したかを入れる。すでに入っているモデルの版の隣に置く。
--
-- リリースは、コード・モデル・ルールでできている。モデルの名前しか持たないスコアは、ルールだけを変えて
-- モデルを変えなかったリリースまでたどれない。そういうリリースを戻したあとに探して計算し直すべきなのは、
-- まさにそのスコアである（docs/adr/0029）。
-- この migration より前に採点した行は NULL のまま: その時点のルールは、記録していなかった。

ALTER TABLE scores ADD COLUMN rules_version text;

-- The health check of a release reads the newest scores first.
-- リリースの健康の検査は、新しいスコアから読む。
CREATE INDEX scores_scored_at_idx ON scores (scored_at DESC);
