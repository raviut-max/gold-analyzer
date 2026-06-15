-- Run this in the Supabase SQL Editor to set up the gold_prices table.
-- If the table already exists with wrong columns, this will recreate it.

DROP TABLE IF EXISTS gold_prices;

CREATE TABLE gold_prices (
    id         BIGSERIAL PRIMARY KEY,
    timestamp  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source     TEXT        NOT NULL,
    symbol     TEXT        NOT NULL,
    price      NUMERIC(12, 4) NOT NULL,
    currency   TEXT        NOT NULL DEFAULT 'USD',
    extra      JSONB
);

-- Allow the script to insert without RLS blocking it
ALTER TABLE gold_prices DISABLE ROW LEVEL SECURITY;

-- Indexes for fast time-range and source queries
CREATE INDEX idx_gold_prices_timestamp ON gold_prices (timestamp DESC);
CREATE INDEX idx_gold_prices_source    ON gold_prices (source);
