-- Run this in the Supabase SQL editor to create the required table.

CREATE TABLE IF NOT EXISTS gold_prices (
    id         BIGSERIAL PRIMARY KEY,
    timestamp  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source     TEXT        NOT NULL,
    symbol     TEXT        NOT NULL,
    price      NUMERIC(12, 4) NOT NULL,
    currency   TEXT        NOT NULL DEFAULT 'USD',
    extra      JSONB
);

-- Optional: index for fast time-range queries
CREATE INDEX IF NOT EXISTS idx_gold_prices_timestamp ON gold_prices (timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_gold_prices_source    ON gold_prices (source);
