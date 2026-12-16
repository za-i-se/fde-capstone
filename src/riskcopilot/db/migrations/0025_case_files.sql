-- Files an analyst attaches to a case: a bank's answer, a merchant's letter, a screenshot.
--
-- They follow the merchant's evidence (0015): the API takes the file unopened into the inbox and
-- writes a row "received"; the intake, a process of its own, reads the text (OCR for an image),
-- replaces every sensitive value by a token, stores that text on the row and deletes the file.
-- The original is never kept and never served: a file may show a full card number or a CVV,
-- which this system stores in no form. What people read is the protected text, and only those
-- who read investigation notes.
--
-- アナリストがケースに付けるファイル: 銀行の回答、加盟店の手紙、画面の写し。
--
-- 加盟店の証拠（0015）と同じ流れ: API はファイルを開かずに受け取り箱へ置き、"received" の行を書く。
-- 別のプロセスである取り込みが文章を読み（画像は OCR）、機密の値をすべてトークンに置き換え、その文章を行に
-- 保存して、ファイルを消す。元のファイルは残さないし、誰にも渡さない: ファイルには、カード番号の全桁や
-- CVV が写っていることがあり、この仕組みは、それをどの形でも保存しないため。人が読むのは、保護した文章だけで、
-- 読めるのは調査メモを読める人だけ。

CREATE TABLE case_files (
    file_id      uuid PRIMARY KEY,
    case_id      bigint NOT NULL REFERENCES cases (case_id),
    uploaded_by  text NOT NULL REFERENCES users (user_id),
    kind         text NOT NULL CHECK (
        kind IN ('bank_response', 'merchant_correspondence', 'screenshot', 'other')
    ),
    format       text NOT NULL CHECK (format IN ('pdf', 'png', 'jpeg')),
    size_bytes   integer NOT NULL CHECK (size_bytes > 0),
    sha256       text NOT NULL,
    status       text NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'added', 'rejected')),
    detail       text NOT NULL DEFAULT '',
    extraction   text CHECK (extraction IN ('pdf', 'ocr')),
    body         text,
    received_at  timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);
CREATE INDEX case_files_case_idx ON case_files (case_id, received_at);
CREATE INDEX case_files_waiting_idx ON case_files (received_at) WHERE status = 'received';
CREATE UNIQUE INDEX case_files_one_per_file ON case_files (case_id, sha256) WHERE status <> 'rejected';

GRANT SELECT, INSERT ON case_files TO {app_role};
