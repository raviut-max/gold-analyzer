-- ─────────────────────────────────────────────────────────────────────────────
-- Gold Analyzer — full schema (fresh environments)
-- For EXISTING tables, use the ALTER TABLE section at the bottom.
-- ─────────────────────────────────────────────────────────────────────────────

-- ── gold_prices ───────────────────────────────────────────────────────────────
DROP TABLE IF EXISTS gold_signals;
DROP TABLE IF EXISTS gold_prices;

CREATE TABLE gold_prices (
    id          BIGSERIAL       PRIMARY KEY,
    timestamp   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    source      TEXT            NOT NULL,           -- 'yfinance' | 'swissquote'
    symbol      TEXT            NOT NULL,           -- 'GC=F' | 'XAU/USD'
    price       NUMERIC(12, 4)  NOT NULL,
    currency    TEXT            NOT NULL DEFAULT 'USD',
    volume      NUMERIC,                            -- yfinance only
    sar_value   NUMERIC(12, 4),                     -- Parabolic SAR price level
    sar_trend   TEXT            CHECK (sar_trend IN ('up', 'down')),
    trend_score SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),
    extra       JSONB           -- rolling vol avgs, ratios, sar_reversal flag, …
);

ALTER TABLE gold_prices DISABLE ROW LEVEL SECURITY;

CREATE INDEX idx_gp_timestamp  ON gold_prices (timestamp DESC);
CREATE INDEX idx_gp_source     ON gold_prices (source);
CREATE INDEX idx_gp_sar_trend  ON gold_prices (sar_trend)  WHERE sar_trend  IS NOT NULL;
CREATE INDEX idx_gp_score      ON gold_prices (trend_score) WHERE trend_score IS NOT NULL;

-- ── gold_signals ──────────────────────────────────────────────────────────────
-- Discrete signal events: one row per fired signal per tick.
-- signal_type values: TREND_START | FALSE_REVERSAL | EXHAUSTION | SIDEWAYS
CREATE TABLE gold_signals (
    id          BIGSERIAL       PRIMARY KEY,
    timestamp   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    signal_type TEXT            NOT NULL
                    CHECK (signal_type IN
                        ('TREND_START','FALSE_REVERSAL','EXHAUSTION','SIDEWAYS')),
    direction   TEXT            CHECK (direction IN ('up', 'down')),
    trend_score SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),
    price       NUMERIC(12, 4)  NOT NULL,
    volume      NUMERIC,
    vol_ratio   NUMERIC(8, 4),
    sar_value   NUMERIC(12, 4),
    detail      JSONB           -- full signal dict for debugging
);

ALTER TABLE gold_signals DISABLE ROW LEVEL SECURITY;

CREATE INDEX idx_gs_timestamp   ON gold_signals (timestamp DESC);
CREATE INDEX idx_gs_signal_type ON gold_signals (signal_type);
CREATE INDEX idx_gs_direction   ON gold_signals (direction) WHERE direction IS NOT NULL;


-- ─────────────────────────────────────────────────────────────────────────────
-- EXISTING TABLE? Run these instead of the DROP+CREATE above:
-- ─────────────────────────────────────────────────────────────────────────────

-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_value   NUMERIC(12,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_trend   TEXT CHECK (sar_trend IN ('up','down'));
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS trend_score SMALLINT CHECK (trend_score BETWEEN 0 AND 100);

-- CREATE TABLE IF NOT EXISTS gold_signals (
--     id          BIGSERIAL       PRIMARY KEY,
--     timestamp   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
--     signal_type TEXT            NOT NULL
--                     CHECK (signal_type IN
--                         ('TREND_START','FALSE_REVERSAL','EXHAUSTION','SIDEWAYS')),
--     direction   TEXT            CHECK (direction IN ('up', 'down')),
--     trend_score SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),
--     price       NUMERIC(12, 4)  NOT NULL,
--     volume      NUMERIC,
--     vol_ratio   NUMERIC(8, 4),
--     sar_value   NUMERIC(12, 4),
--     detail      JSONB
-- );
-- ALTER TABLE gold_signals DISABLE ROW LEVEL SECURITY;
-- CREATE INDEX IF NOT EXISTS idx_gs_timestamp   ON gold_signals (timestamp DESC);
-- CREATE INDEX IF NOT EXISTS idx_gs_signal_type ON gold_signals (signal_type);
-- CREATE INDEX IF NOT EXISTS idx_gs_direction   ON gold_signals (direction) WHERE direction IS NOT NULL;
