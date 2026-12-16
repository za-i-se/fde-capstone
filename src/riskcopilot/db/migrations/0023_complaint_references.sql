-- Which transactions and disputes each complaint names, kept as rows.
--
-- A complaint is linked to a dispute when its text names the dispute's transaction or the dispute
-- itself. Searching 10,000 texts for every open dispute took half a minute, too slow for a filter
-- in a list. The IDs a complaint names are written down once, when it is stored, and the link is
-- an indexed lookup. The rows that exist are filled in here; ingestion adds them from now on
-- (riskcopilot.db.repository).
--
-- 苦情が名前を挙げている取引と異議を、行として持つ。
--
-- 苦情は、その文章が異議の取引か、異議そのものを名指ししているときに、異議と結び付く。開いている異議の
-- すべてについて 10,000 件の文章を探すと 30 秒かかり、一覧の絞り込みには遅すぎた。苦情が名指しする ID を、
-- 保存するときに一度だけ書き出しておけば、結び付きは索引を引くだけになる。すでにある行は、ここで埋める。
-- これから先は、取り込みが足す（riskcopilot.db.repository）。

CREATE TABLE complaint_references (
    doc_id    text NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    reference text NOT NULL,
    PRIMARY KEY (doc_id, reference)
);
CREATE INDEX complaint_references_reference_idx ON complaint_references (reference);

INSERT INTO complaint_references (doc_id, reference)
SELECT DISTINCT d.doc_id, m[1]
FROM documents d, regexp_matches(d.body, '\m(T-[0-9]+|CB-[0-9]+)\M', 'g') m
WHERE d.kind = 'complaint';

GRANT SELECT ON complaint_references TO {app_role};
