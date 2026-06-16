-- ─────────────────────────────────────────────────────────────────────────────
-- Gold Analyzer — full schema  (drop + recreate for fresh environments)
-- For EXISTING tables use the ALTER TABLE section at the bottom.
-- ─────────────────────────────────────────────────────────────────────────────

DROP TABLE IF EXISTS gold_signals;
DROP TABLE IF EXISTS gold_prices;

-- ── gold_prices ───────────────────────────────────────────────────────────────
CREATE TABLE gold_prices (
    id            BIGSERIAL       PRIMARY KEY,
    timestamp     TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    source        TEXT            NOT NULL,           -- 'yfinance' | 'swissquote'
    symbol        TEXT            NOT NULL,           -- 'GC=F'     | 'XAU/USD'
    price         NUMERIC(12, 4)  NOT NULL,
    currency      TEXT            NOT NULL DEFAULT 'USD',

    -- yfinance volume (raw tick volume from fast_info)
    volume        NUMERIC,

    -- Parabolic SAR
    sar_value     NUMERIC(12, 4),
    sar_trend     TEXT            CHECK (sar_trend IN ('up', 'down')),

    -- Bollinger Bands (20, 2)
    bb_upper      NUMERIC(12, 4),
    bb_middle     NUMERIC(12, 4),
    bb_lower      NUMERIC(12, 4),
    bb_bandwidth  NUMERIC(10, 4),   -- ((upper-lower)/middle) × 100  in %
    bb_percent_b  NUMERIC(8,  4),   -- (price - lower) / (upper - lower)

    -- Derived state
    market_state  TEXT            CHECK (market_state IN
                                    ('SQUEEZE','EXPANSION','TRENDING','CONSOLIDATION','NORMAL')),
    trend_score   SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),

    -- Rolling volume averages + all other computed fields
    extra         JSONB
);

ALTER TABLE gold_prices DISABLE ROW LEVEL SECURITY;

CREATE INDEX idx_gp_timestamp    ON gold_prices (timestamp DESC);
CREATE INDEX idx_gp_source       ON gold_prices (source);
CREATE INDEX idx_gp_sar_trend    ON gold_prices (sar_trend)    WHERE sar_trend    IS NOT NULL;
CREATE INDEX idx_gp_market_state ON gold_prices (market_state) WHERE market_state IS NOT NULL;
CREATE INDEX idx_gp_score        ON gold_prices (trend_score)  WHERE trend_score  IS NOT NULL;
CREATE INDEX idx_gp_bb_state     ON gold_prices (market_state, timestamp DESC);

-- ── gold_signals ──────────────────────────────────────────────────────────────
-- One row per fired signal per tick.
-- signal_type covers both SAR/Volume signals and BB signals.
CREATE TABLE gold_signals (
    id          BIGSERIAL       PRIMARY KEY,
    timestamp   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    signal_type TEXT            NOT NULL,   -- see list below; no CHECK for extensibility
    direction   TEXT            CHECK (direction IN ('up', 'down')),
    trend_score SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),
    price       NUMERIC(12, 4)  NOT NULL,
    volume      NUMERIC,
    vol_ratio   NUMERIC(8, 4),
    sar_value   NUMERIC(12, 4),
    detail      JSONB           -- full signal dict (type, direction, vol_ratio, …)
);

-- signal_type values:
--   SAR / Volume-Price (SignalEngine):  TREND_START | FALSE_REVERSAL | EXHAUSTION | SIDEWAYS
--   Bollinger Bands    (BBMonitor):     HIGH_CONFIDENCE_ENTRY | FALSE_BREAKOUT |
--                                       BB_SQUEEZE | BB_EXPANSION | BB_TRENDING | BB_CONSOLIDATION

ALTER TABLE gold_signals DISABLE ROW LEVEL SECURITY;

CREATE INDEX idx_gs_timestamp   ON gold_signals (timestamp DESC);
CREATE INDEX idx_gs_signal_type ON gold_signals (signal_type);
CREATE INDEX idx_gs_direction   ON gold_signals (direction)   WHERE direction IS NOT NULL;
CREATE INDEX idx_gs_score       ON gold_signals (trend_score) WHERE trend_score IS NOT NULL;


-- ─────────────────────────────────────────────────────────────────────────────
-- EXISTING TABLE — run these instead of DROP + CREATE above
-- ─────────────────────────────────────────────────────────────────────────────

-- -- Parabolic SAR columns (if not yet added):
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_value   NUMERIC(12,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS sar_trend   TEXT CHECK (sar_trend IN ('up','down'));

-- -- Trend score (if not yet added):
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS trend_score SMALLINT CHECK (trend_score BETWEEN 0 AND 100);

-- -- Bollinger Bands columns (NEW):
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS bb_upper     NUMERIC(12,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS bb_middle    NUMERIC(12,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS bb_lower     NUMERIC(12,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS bb_bandwidth NUMERIC(10,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS bb_percent_b NUMERIC(8,4);
-- ALTER TABLE gold_prices ADD COLUMN IF NOT EXISTS market_state TEXT
--     CHECK (market_state IN ('SQUEEZE','EXPANSION','TRENDING','CONSOLIDATION','NORMAL'));

-- -- gold_signals table (NEW — no CHECK on signal_type for extensibility):
-- CREATE TABLE IF NOT EXISTS gold_signals (
--     id          BIGSERIAL       PRIMARY KEY,
--     timestamp   TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
--     signal_type TEXT            NOT NULL,
--     direction   TEXT            CHECK (direction IN ('up', 'down')),
--     trend_score SMALLINT        CHECK (trend_score BETWEEN 0 AND 100),
--     price       NUMERIC(12,4)   NOT NULL,
--     volume      NUMERIC,
--     vol_ratio   NUMERIC(8,4),
--     sar_value   NUMERIC(12,4),
--     detail      JSONB
-- );
-- ALTER TABLE gold_signals DISABLE ROW LEVEL SECURITY;
-- CREATE INDEX IF NOT EXISTS idx_gs_timestamp   ON gold_signals (timestamp DESC);
-- CREATE INDEX IF NOT EXISTS idx_gs_signal_type ON gold_signals (signal_type);
-- CREATE INDEX IF NOT EXISTS idx_gs_direction   ON gold_signals (direction) WHERE direction IS NOT NULL;
