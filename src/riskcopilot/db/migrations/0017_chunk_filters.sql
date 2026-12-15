-- Three more things to filter a search by, kept on the chunk itself.
--
-- The brief asks for search "with metadata filters (merchant, reason code, payment method, date)".
-- A chunk already says which merchant and dispute it belongs to. It now also says the reason code
-- and the payment method of that dispute, and the day its document was received. They are on the
-- chunk, and not looked up in the disputes table at search time, because the vector side of the
-- search has no tables to join: what a filter needs has to lie beside the vector, and the
-- full-text side is given the same columns so that both sides filter by the same values.
--
-- A chunk of a policy has none of the three, a complaint only the day: NULL, and a search that
-- filters by a field leaves out the chunks that do not have it.
--
-- 検索の絞り込みに使うものを3つ、チャンクそのものに持たせる。
--
-- 課題文は、検索に「metadata filter（加盟店、reason code、支払い方法、日付）」を求めている。チャンクには、
-- すでに加盟店と dispute が入っている。ここで、その dispute の reason code と支払い方法、文書を受け取った
-- 日を足す。検索のときに disputes の表を引くのではなく、チャンクに持たせる理由: ベクトルの側の検索には、
-- 結合できる表がない。絞り込みに要る値は、ベクトルの隣に置く必要がある。全文の側にも同じ列を持たせ、
-- 両方が同じ値で絞り込めるようにする。
--
-- ポリシーのチャンクには3つともなく、苦情には日だけがある: NULL にする。ある項目で絞り込む検索は、
-- その項目を持たないチャンクを外す。

ALTER TABLE chunks ADD COLUMN reason_code text;
ALTER TABLE chunks ADD COLUMN payment_method text;
ALTER TABLE chunks ADD COLUMN document_date date;

CREATE INDEX chunks_reason_code_idx ON chunks (reason_code) WHERE reason_code IS NOT NULL;
CREATE INDEX chunks_document_date_idx ON chunks (document_date) WHERE document_date IS NOT NULL;
