-- Chunks: the units that search works on, cut from the stored documents.
--
-- A policy is cut into its sections, so that an answer can cite "POL-007, Card verification
-- values" and not a whole document. Complaints and evidence are short and stay whole, or are cut
-- at paragraph ends when they are long. The text of a chunk is the protected text of its
-- document: nothing here was ever in clear.
--
-- `search` is the full-text index of the chunk (title weighted above section above text). It is
-- what keyword search reads, and what search falls back to when the vector database is down.
-- `audience` says who may be shown the chunk:
--   staff       every member of staff (policies)
--   case_work   people working on disputes and cases (complaints, merchant evidence)
--   restricted  fraud investigation notes; only named roles (none exist before step 7)
-- Every search states the audiences it may see; without that it gets `staff` only.
-- `content_hash` lets the indexer tell an unchanged chunk from a changed one.
--
-- チャンク: 検索の単位。保存した文書から切り出す。
--
-- ポリシーは節ごとに切る。答えが、文書全体ではなく「POL-007 の Card verification values」を
-- 出典にできるようにするため。苦情と証拠は短いので、そのまま1つにする。長いものは段落の切れ目で切る。
-- チャンクの文章は、文書の保護した文章そのもの。ここにあるものが平文だったことはない。
--
-- `search` は、チャンクの全文検索の索引（題名 > 節の名前 > 本文の順に重みを付ける）。キーワード検索が
-- 読むもので、ベクトル DB が落ちているときに検索が頼るものでもある。
-- `audience` は、そのチャンクを誰に見せてよいか:
--   staff       社員全員（ポリシー）
--   case_work   異議とケースを担当する人（苦情、加盟店の証拠）
--   restricted  不正調査のメモ。決まった役割だけ（ステップ7より前には存在しない）
-- 検索は、見てよい範囲を必ず指定する。指定しなければ `staff` だけになる。
-- `content_hash` で、索引を作る側が、変わっていないチャンクと変わったチャンクを見分ける。

CREATE TABLE chunks (
    chunk_id      text PRIMARY KEY,
    doc_id        text NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    position      integer NOT NULL,
    kind          text NOT NULL CHECK (kind IN ('complaint', 'evidence', 'policy')),
    title         text NOT NULL DEFAULT '',
    section       text NOT NULL DEFAULT '',
    text          text NOT NULL CHECK (text <> ''),
    dispute_id    text,
    merchant_id   text,
    declared_type text,
    audience      text NOT NULL CHECK (audience IN ('staff', 'case_work', 'restricted')),
    content_hash  text NOT NULL,
    search        tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', title), 'A')
        || setweight(to_tsvector('english', section), 'B')
        || setweight(to_tsvector('english', text), 'D')
    ) STORED,
    UNIQUE (doc_id, position)
);
CREATE INDEX chunks_search_idx ON chunks USING gin (search);
CREATE INDEX chunks_dispute_idx ON chunks (dispute_id);

-- The indexer runs as the application role: it reads protected documents and writes chunks.
-- It also records a security event when it refuses to index a chunk.
-- 索引を作る処理は、アプリ用の役割で動く: 保護した文書を読み、チャンクを書く。
-- チャンクを索引に入れるのを断ったときは、セキュリティイベントも残す。
GRANT SELECT, INSERT, UPDATE, DELETE ON chunks TO {app_role};
GRANT INSERT ON security_events TO {app_role};
