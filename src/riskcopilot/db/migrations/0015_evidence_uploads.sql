-- Evidence that a merchant user submits from the console.
--
-- The API takes the file and keeps it unopened in an inbox folder; a row here says what was
-- submitted, by whom and for which dispute. The intake (riskcopilot.ingestion.intake), which runs
-- with the ingestion's rights, reads the file, protects its text, stores it as a document of the
-- dispute, deletes the file and writes the outcome here.
--
-- What is never stored: the name the file had on the merchant's machine. A file name can hold a
-- customer's name ("invoice_A_Sharma.pdf"); the inbox file is named by the upload's ID.
--
-- The same file submitted twice for one dispute is one upload (the hash is unique per dispute
-- among the uploads that were not rejected).
--
-- The application role inserts and reads. Only the owner role changes a row.
--
-- 加盟店ユーザーがコンソールから出す証拠。
--
-- API はファイルを受け取り、開かずに受け取り箱のフォルダに置く。ここの行が、何を、誰が、どの異議に出したかを
-- 表す。取り込みの権限で動く処理（riskcopilot.ingestion.intake）が、ファイルを読み、文章を保護し、その異議の
-- 文書として保存し、ファイルを消し、結果をここに書く。
--
-- 保存しないもの: 加盟店の機械の上での、ファイルの名前。ファイル名には、顧客の氏名が入りうる
-- （"invoice_A_Sharma.pdf"）。受け取り箱のファイルの名前は、受付の ID から付ける。
--
-- 同じファイルを、同じ異議に2回出しても、受付は1つ（却下されていない受付の中で、ハッシュは異議ごとに一意）。
--
-- アプリ用の役割は、挿入と読み取りだけ。行を変えられるのは、持ち主の役割だけ。

CREATE TABLE evidence_uploads (
    upload_id     uuid PRIMARY KEY,
    evidence_id   text NOT NULL UNIQUE,
    dispute_id    text NOT NULL REFERENCES disputes (dispute_id),
    merchant_id   text NOT NULL REFERENCES merchants (merchant_id),
    uploaded_by   text NOT NULL REFERENCES users (user_id),
    declared_type text NOT NULL CHECK (
        declared_type IN ('order_confirmation', 'delivery_proof', 'customer_history', 'merchant_notes')
    ),
    format        text NOT NULL CHECK (format IN ('pdf', 'png', 'jpeg')),
    size_bytes    integer NOT NULL CHECK (size_bytes > 0),
    sha256        text NOT NULL,
    status        text NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'added', 'rejected')),
    detail        text NOT NULL DEFAULT '',
    received_at   timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);
CREATE INDEX evidence_uploads_dispute_idx ON evidence_uploads (dispute_id, received_at);
CREATE INDEX evidence_uploads_waiting_idx ON evidence_uploads (received_at) WHERE status = 'received';
CREATE UNIQUE INDEX evidence_uploads_one_per_file ON evidence_uploads (dispute_id, sha256)
    WHERE status <> 'rejected';

GRANT SELECT, INSERT ON evidence_uploads TO {app_role};
