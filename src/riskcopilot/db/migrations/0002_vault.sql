-- The vault lives in a schema of its own, so that access to it is granted separately from
-- everything else. It holds ciphertext only (AES-256-GCM, see protection/vault.py).
-- 保管庫は専用のスキーマに置く。ほかのものとは別に、アクセスを許可できるようにするため。
-- 入るのは暗号文だけ（AES-256-GCM。protection/vault.py を参照）。

CREATE SCHEMA vault;
REVOKE ALL ON SCHEMA vault FROM PUBLIC;

CREATE TABLE vault.entries (
    token      text PRIMARY KEY,
    kind       text NOT NULL,
    ciphertext bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
