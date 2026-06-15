-- Run this in the Supabase SQL Editor to set up the gold_prices table.
-- DROP + CREATE ensures the schema is always correct.

DROP TABLE IF EXISTS gold_prices;

CREATE TABLE gold_prices (
    id         BIGSERIAL PRIMARY KEY,
    timestamp  TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    source     TEXT           NOT NULL,
    symbol     TEXT           NOT NULL,
    price      NUMERIC(12, 4) NOT NULL,
    currency   TEXT           NOT NULL DEFAULT 'USD',
    volume     NUMERIC,
    extra      JSONB
);

-- Allow server-side inserts without RLS blocking
ALTER TABLE gold_prices DISABLE ROW LEVEL SECURITY;

-- Indexes for fast time-range and source queries
CREATE INDEX idx_gold_prices_timestamp ON gold_prices (timestamp DESC);
CREATE INDEX idx_gold_prices_source    ON gold_prices (source);

-- If the table already exists and you only want to add the volume column:
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS volume NUMERIC;
