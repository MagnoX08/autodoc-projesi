-- `invoices` (table) tanımı.
CREATE TABLE IF NOT EXISTS invoices (
    id BIGINT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    total_amount NUMERIC(12, 2) NOT NULL
);
