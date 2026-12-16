-- Source files an administrator hands over in the console: transactions, chargeback files and,
-- later, logs, complaints and policies. The API takes a file unopened; the intake inspects it
-- (ADR 0037), takes in what passed and writes the outcome here. The file itself is deleted once
-- read: a refused file may hold a card number, and a file that is not kept cannot leak.
-- 管理者がコンソールから渡すソースのファイル: 取引、チャージバックのファイル、あとでログ・苦情・ポリシー。
-- API はファイルを開かずに受け取り、intake が確認し（ADR 0037）、通ったものを取り込み、結果をここに書く。
-- ファイルそのものは、読んだら消す: 断ったファイルにはカード番号があるかもしれず、残さないファイルは漏れない。

CREATE TABLE source_files (
    file_id      uuid PRIMARY KEY,
    name         text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    size_bytes   integer NOT NULL CHECK (size_bytes > 0),
    sha256       text NOT NULL,
    uploaded_by  text NOT NULL REFERENCES users (user_id),
    received_at  timestamptz NOT NULL DEFAULT now(),
    status       text NOT NULL DEFAULT 'received'
                 CHECK (status IN ('received', 'taken_in', 'refused', 'held', 'seen_before', 'failed')),
    result       jsonb,
    finished_at  timestamptz
);

CREATE INDEX source_files_received_idx ON source_files (received_at DESC);
CREATE INDEX source_files_waiting_idx ON source_files (received_at) WHERE status = 'received';

GRANT SELECT, INSERT ON source_files TO {app_role};
