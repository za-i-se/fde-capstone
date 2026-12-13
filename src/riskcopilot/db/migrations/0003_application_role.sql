-- What the application role (worker and API) may do. It reads the protected tables and writes
-- transactions. It is granted nothing on the vault schema: the database itself refuses a query
-- on vault.entries, whatever the application code does.
-- The role name is filled in by the migration runner ({app_role}).
-- アプリ用の役割（ワーカーと API）に許すこと。保護した表を読み、取引を書ける。
-- 保管庫のスキーマには何も許可しない。アプリのコードが何をしても、vault.entries への問い合わせは
-- データベース自身が断る。役割の名前は、適用する部品が埋める（{app_role}）。

GRANT USAGE ON SCHEMA public TO {app_role};
GRANT SELECT ON merchants, reason_codes, transactions, disputes, log_events, documents, token_masks,
    ingestion_runs, rejected_records, security_events TO {app_role};
GRANT INSERT ON transactions TO {app_role};
