-- Core tables. Every table holds protected data only: tokens, masks, harmless parts, protected text.
-- A primary key on the source's own identifier is what makes ingestion idempotent: the same
-- record arriving twice cannot become two rows.
-- 中心になる表。どの表にも、保護したあとのデータしか入らない: トークン、マスク、害のない部分、
-- 保護した文章。ソース自身の ID を主キーにすることで、取り込みが冪等になる:
-- 同じレコードが2回届いても、行が2つになることはない。

CREATE TABLE merchants (
    merchant_id              text PRIMARY KEY,
    legal_name               text NOT NULL,
    category                 text,
    city                     text,
    onboarded_on             date,
    settlement_account_token text,
    settlement_ifsc_token    text,
    settlement_bank_code     text
);

-- The reason codes of each card network, mapped to our own dispute categories (reference data).
-- カードネットワークごとの理由コードと、こちらの異議の種類との対応（参照データ）。
CREATE TABLE reason_codes (
    network           text   NOT NULL,
    reason_code       text   NOT NULL,
    category          text   NOT NULL,
    description       text   NOT NULL,
    response_days     integer NOT NULL,
    required_evidence text[] NOT NULL,
    PRIMARY KEY (network, reason_code)
);

-- Filled by the worker from the event stream (step 3b). No clear card number column exists.
-- イベントストリームから、ワーカーが書き込む（ステップ 3b）。平文のカード番号の列は存在しない。
CREATE TABLE transactions (
    txn_id                 text PRIMARY KEY,
    occurred_at            timestamptz NOT NULL,
    amount                 numeric(14, 2) NOT NULL,
    currency               text NOT NULL,
    payment_method         text NOT NULL CHECK (payment_method IN ('card', 'upi', 'wallet', 'netbanking')),
    txn_type               text NOT NULL,
    txn_kind               text NOT NULL CHECK (txn_kind IN ('purchase', 'refund')),
    refund_of              text,
    card_token             text,
    card_bin               text,
    card_last4             text,
    upi_token              text,
    wallet_token           text,
    account_token          text,
    ifsc_token             text,
    bank_code              text,
    customer_ref           text NOT NULL,
    name_token             text,
    email_token            text,
    phone_token            text,
    merchant_id            text NOT NULL,
    device_token           text,
    ip_token               text,
    subnet_token           text,
    beneficiary_token      text,
    beneficiary_ifsc_token text,
    beneficiary_bank_code  text,
    channel                text NOT NULL CHECK (channel IN ('batch', 'stream')),
    ingested_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX transactions_customer_idx ON transactions (customer_ref, occurred_at);
CREATE INDEX transactions_merchant_idx ON transactions (merchant_id, occurred_at);
CREATE INDEX transactions_device_idx ON transactions (device_token);
CREATE INDEX transactions_subnet_idx ON transactions (subnet_token);

CREATE TABLE disputes (
    dispute_id        text PRIMARY KEY,
    network           text NOT NULL,
    txn_id            text NOT NULL,
    reason_code       text NOT NULL,
    reason_text       text,
    amount            numeric(14, 2) NOT NULL,
    currency          text NOT NULL,
    payment_method    text,
    instrument_token  text,
    instrument_bin    text,
    instrument_last4  text,
    holder_name_token text,
    merchant_id       text NOT NULL,
    received_at       timestamptz NOT NULL,
    due_at            timestamptz NOT NULL,
    status            text NOT NULL CHECK (status IN ('open', 'responded', 'won', 'lost')),
    responded_at      timestamptz,
    -- The deadline exactly as the network wrote it (network B reports India time).
    -- ネットワークが書いたままの期限（ネットワーク B はインド時間で報告する）。
    due_at_as_received text NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX disputes_txn_idx ON disputes (txn_id);
CREATE INDEX disputes_due_idx ON disputes (status, due_at);

CREATE TABLE log_events (
    event_id      text PRIMARY KEY,
    occurred_at   timestamptz NOT NULL,
    source        text NOT NULL,
    event         text NOT NULL,
    level         text,
    customer_ref  text,
    txn_id        text,
    merchant_id   text,
    method        text,
    response_code text,
    latency_ms    integer,
    host          text,
    program       text,
    device_token  text,
    device_os     text,
    app_version   text,
    ip_token      text,
    subnet_token  text,
    email_token   text,
    card_bin      text,
    card_last4    text,
    message       text
);
CREATE INDEX log_events_time_idx ON log_events (event, occurred_at);
CREATE INDEX log_events_device_idx ON log_events (device_token);

-- The common document model: complaints, emails, merchant evidence and policies.
-- 共通の文書モデル: 苦情、メール、加盟店の証拠、ポリシー。
CREATE TABLE documents (
    doc_id             text PRIMARY KEY,
    kind               text NOT NULL CHECK (kind IN ('complaint', 'evidence', 'policy')),
    source_id          text NOT NULL,
    format             text NOT NULL CHECK (format IN ('text', 'eml', 'pdf', 'image')),
    received_at        timestamptz,
    channel            text,
    sender_name_token  text,
    sender_email_token text,
    sender_phone_token text,
    subject            text,
    body               text NOT NULL,
    dispute_id         text,
    merchant_id        text,
    declared_type      text,
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind, source_id)
);
CREATE INDEX documents_dispute_idx ON documents (dispute_id);

-- The display form of every token. It lets a screen show "v***@mail.example" without the vault.
-- トークンごとの表示用の形。保管庫を開けずに、画面に "v***@mail.example" と出せる。
CREATE TABLE token_masks (
    token text PRIMARY KEY,
    kind  text NOT NULL,
    mask  text NOT NULL
);

-- One row per ingested file: what was read, stored, already there and rejected.
-- 取り込んだファイルごとに1行: 読んだ数、入った数、既にあった数、落ちた数。
CREATE TABLE ingestion_runs (
    run_id         uuid PRIMARY KEY,
    source         text NOT NULL,
    file_name      text NOT NULL,
    file_sha256    text NOT NULL,
    started_at     timestamptz NOT NULL DEFAULT now(),
    finished_at    timestamptz,
    status         text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    failure        text,
    records_read   integer NOT NULL DEFAULT 0,
    inserted       integer NOT NULL DEFAULT 0,
    updated        integer NOT NULL DEFAULT 0,
    duplicates     integer NOT NULL DEFAULT 0,
    rejected       integer NOT NULL DEFAULT 0,
    -- Counts of events that are too frequent to keep one by one, such as removed CVVs.
    -- 1件ずつ残すには多すぎるイベントの件数（取り除いた CVV など）。
    event_counts   jsonb NOT NULL DEFAULT '{}'
);

-- A record that could not be ingested: where it was and what kind of error. Never its content.
-- 取り込めなかったレコード: どこにあったかと、エラーの種類。中身は決して入れない。
CREATE TABLE rejected_records (
    run_id     uuid NOT NULL REFERENCES ingestion_runs (run_id),
    position   integer NOT NULL,
    error_kind text NOT NULL,
    PRIMARY KEY (run_id, position)
);

-- Security events worth keeping one by one: a secret or a card number found inside a text.
-- 1件ずつ残す価値のあるセキュリティイベント: 文章の中で見つかったシークレットやカード番号。
CREATE TABLE security_events (
    event_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    run_id     uuid REFERENCES ingestion_runs (run_id),
    kind       text NOT NULL,
    source     text NOT NULL,
    field_name text NOT NULL,
    detail     text NOT NULL DEFAULT '',
    record_ref text NOT NULL
);
