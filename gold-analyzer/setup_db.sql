-- Full table setup (drops and recreates — use for fresh environments).
-- For existing tables, use the ALTER TABLE section at the bottom instead.

DROP TABLE IF EXISTS gold_prices;

CREATE TABLE gold_prices (
    id        BIGSERIAL      PRIMARY KEY,
    timestamp TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    source    TEXT           NOT NULL,
    symbol    TEXT           NOT NULL,
    price     NUMERIC(12, 4) NOT NULL,
    currency  TEXT           NOT NULL DEFAULT 'USD',
    volume    NUMERIC,
    sar_value NUMERIC(12, 4),
    sar_trend TEXT           CHECK (sar_trend IN ('up', 'down')),
    extra     JSONB
);

ALTER TABLE gold_prices DISABLE ROW LEVEL SECURITY;

CREATE INDEX idx_gold_prices_timestamp ON gold_prices (timestamp DESC);
CREATE INDEX idx_gold_prices_source    ON gold_prices (source);
CREATE INDEX idx_gold_prices_sar_trend ON gold_prices (sar_trend)
    WHERE sar_trend IS NOT NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- If the table ALREADY EXISTS and you only want to add the new columns,
-- run these ALTER TABLE statements instead of the DROP + CREATE above:
-- ─────────────────────────────────────────────────────────────────────────────
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_value NUMERIC(12, 4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_trend TEXT
--     CHECK (sar_trend IN ('up', 'down'));
