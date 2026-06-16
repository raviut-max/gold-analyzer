"""
Bollinger Bands indicator with market state detection and triple-confirmation signals.

Pure function:
  bollinger_bands(closes, period, std_mult)
    → (upper, middle, lower)

Stateful monitor:
  BBMonitor.update(df, sar_result)
    → result dict with bb_upper/middle/lower/bandwidth/percent_b,
       market_state, and alert_strings sorted by priority.

Market states:
  SQUEEZE      — bandwidth < 2.0%  +  volume quiet  → prepare for breakout
  EXPANSION    — bandwidth growing > 20% from prev  +  vol ≥ 2.0×  +  price outside bands
  TRENDING     — bandwidth > 4.0%  +  price riding upper/lower band (%B > 0.9 or < 0.1)
  CONSOLIDATION— bandwidth contracting  +  price near middle (0.4 < %B < 0.6)  +  vol falling
  NORMAL       — none of the above

Signal types (highest priority first):
  HIGH_CONFIDENCE_ENTRY  (P1) — BB squeeze→breakout + SAR reversal + vol ≥ 2.0×   🚀 95% confidence
  FALSE_BREAKOUT         (P2) — price breaks band + vol < 1.0×                     ⚠️  fakeout
  BB_SQUEEZE             (P3) — bandwidth compressing, prepare                     🔥
  BB_EXPANSION           (P3) — confirmed breakout without squeeze setup            🚀
  BB_TRENDING            (P4) — strong trend, hold position                        📈
  BB_CONSOLIDATION       (P5) — wait for next move                                 🔄
"""

from __future__ import annotations

import math
import pandas as pd
from typing import Optional

# ── BB parameters ─────────────────────────────────────────────────────────────
BB_PERIOD     = 20
BB_STD_MULT   = 2.0

# ── detection thresholds ──────────────────────────────────────────────────────
# NOTE: These defaults are calibrated for 1-minute GC=F gold candles where
# typical intraday bandwidth is 0.02–0.50%.  For daily/hourly candles use
# the values the user originally specified (SQUEEZE=2.0, TRENDING=4.0).
# All thresholds are BBMonitor constructor parameters and can be overridden
# via CLI: --bb-squeeze-bw and --bb-trend-bw.
SQUEEZE_BW          = 0.10  # % bandwidth  ≤ this → SQUEEZE  (2.0 for daily candles)
TRENDING_BW         = 0.35  # % bandwidth  > this → TRENDING (4.0 for daily candles)
EXPANSION_BW_GROWTH = 20.0  # % relative increase in bandwidth → expansion trigger
VOL_BREAKOUT        = 2.0   # vol ratio ≥ this confirms breakout
VOL_SQUEEZE         = 1.0   # vol ratio  ≤ this required for squeeze (note: ≤, not <)
VOL_FALSE_BREAK     = 1.0   # vol ratio  < this with outside-band price → false breakout
TRENDING_PB_HIGH    = 0.9   # %B ≥ this  → price riding upper band
TRENDING_PB_LOW     = 0.1   # %B ≤ this  → price riding lower band
CONSOL_PB_LOW       = 0.4   # consolidation %B lower bound
CONSOL_PB_HIGH      = 0.6   # consolidation %B upper bound

# remember a squeeze for this many ticks (for triple confirmation)
SQUEEZE_MEMORY_TICKS = 10

# ── signal type constants ─────────────────────────────────────────────────────
HIGH_CONFIDENCE_ENTRY = "HIGH_CONFIDENCE_ENTRY"
FALSE_BREAKOUT        = "FALSE_BREAKOUT"
BB_SQUEEZE            = "BB_SQUEEZE"
BB_EXPANSION          = "BB_EXPANSION"
BB_TRENDING           = "BB_TRENDING"
BB_CONSOLIDATION      = "BB_CONSOLIDATION"

_PRIORITY: dict[str, int] = {
    HIGH_CONFIDENCE_ENTRY: 1,
    FALSE_BREAKOUT:        2,
    BB_SQUEEZE:            3,
    BB_EXPANSION:          3,
    BB_TRENDING:           4,
    BB_CONSOLIDATION:      5,
}
# ─────────────────────────────────────────────────────────────────────────────


def bollinger_bands(
    closes: list[float],
    period: int    = BB_PERIOD,
    std_mult: float = BB_STD_MULT,
) -> tuple[float, float, float]:
    """
    Compute Bollinger Bands for the last `period` closes.
    Uses population standard deviation (same as TradingView default).
    Returns (upper, middle, lower).
    """
    if len(closes) < period:
        period = len(closes)
    window   = closes[-period:]
    mean     = sum(window) / period
    variance = sum((x - mean) ** 2 for x in window) / period
    std      = math.sqrt(variance)
    upper    = mean + std_mult * std
    lower    = mean - std_mult * std
    return round(upper, 4), round(mean, 4), round(lower, 4)


class BBMonitor:
    """
    Stateful Bollinger Bands monitor.

    Call update(df, sar_result) each tick with the latest 1-minute candle
    DataFrame.  The monitor tracks bandwidth history and squeeze memory so it
    can produce triple-confirmation signals when all conditions align.
    """

    def __init__(
        self,
        period:        int   = BB_PERIOD,
        std_mult:      float = BB_STD_MULT,
        squeeze_bw:    float = SQUEEZE_BW,
        trending_bw:   float = TRENDING_BW,
        expansion_pct: float = EXPANSION_BW_GROWTH,
        vol_breakout:  float = VOL_BREAKOUT,
    ) -> None:
        self.period        = period
        self.std_mult      = std_mult
        self.squeeze_bw    = squeeze_bw
        self.trending_bw   = trending_bw
        self.expansion_pct = expansion_pct
        self.vol_breakout  = vol_breakout

        self._prev_bandwidth:      Optional[float] = None
        self._prev_vol_ratio:      Optional[float] = None
        self._ticks_since_squeeze: int             = SQUEEZE_MEMORY_TICKS + 1
        self._tick_count:          int             = 0

    # ── public ───────────────────────────────────────────────────────────────

    def update(
        self,
        df:         pd.DataFrame,
        sar_result: Optional[dict] = None,
    ) -> Optional[dict]:
        """
        Compute BB values and detect market state for one tick.

        Parameters:
          df         — 1-min OHLCV DataFrame from yfinance (needs Close + Volume)
          sar_result — dict from SARMonitor.update(); used for triple confirmation

        Returns a result dict or None if the DataFrame has too few bars.
        """
        if df is None or len(df) < self.period:
            return None

        closes  = df["Close"].tolist()
        volumes = df["Volume"].tolist()

        # ── Bollinger Band values ────────────────────────────────────────────
        upper, middle, lower = bollinger_bands(closes, self.period, self.std_mult)

        current_price = closes[-1]
        current_vol   = volumes[-1]
        avg_vol_20    = sum(volumes[-self.period:]) / self.period
        vol_ratio     = round(current_vol / avg_vol_20, 3) if avg_vol_20 > 0 else None

        bandwidth = round((upper - lower) / middle * 100, 4) if middle > 0 else 0.0
        pct_b     = (
            round((current_price - lower) / (upper - lower), 4)
            if upper != lower else 0.5
        )

        # ── bandwidth trend ──────────────────────────────────────────────────
        bw_change_pct: Optional[float] = None
        if self._prev_bandwidth and self._prev_bandwidth > 0:
            bw_change_pct = (bandwidth - self._prev_bandwidth) / self._prev_bandwidth * 100

        is_expanding   = bw_change_pct is not None and bw_change_pct > 0
        is_contracting = bw_change_pct is not None and bw_change_pct < 0

        self._tick_count += 1

        # ── detect state + signals ───────────────────────────────────────────
        signals:      list[dict] = []
        market_state: str        = "NORMAL"

        price_above   = pct_b > 1.0
        price_below   = pct_b < 0.0
        price_outside = price_above or price_below

        # 1. SQUEEZE ─────────────────────────────────────────────────────────
        if bandwidth <= self.squeeze_bw and (vol_ratio is None or vol_ratio <= VOL_SQUEEZE):
            market_state = "SQUEEZE"
            self._ticks_since_squeeze = 0
            vol_str = f"  vol={vol_ratio:.1f}×" if vol_ratio else ""
            signals.append(self._make(
                BB_SQUEEZE, None, vol_ratio,
                f"🔥 BB SQUEEZE - Prepare for breakout"
                f"  (BW={bandwidth:.2f}%  %B={pct_b:.2f}{vol_str})",
            ))
        else:
            self._ticks_since_squeeze = min(
                self._ticks_since_squeeze + 1, SQUEEZE_MEMORY_TICKS + 1
            )

        # 2. BREAKOUT checks (price outside bands) ───────────────────────────
        if price_outside:
            direction    = "UP" if price_above else "DOWN"
            had_squeeze  = self._ticks_since_squeeze <= SQUEEZE_MEMORY_TICKS
            sar_reversal = bool((sar_result or {}).get("sar_reversal"))

            confirmed_expansion = (
                bw_change_pct is not None
                and bw_change_pct >= self.expansion_pct
                and vol_ratio is not None
                and vol_ratio >= self.vol_breakout
            )

            if confirmed_expansion:
                market_state = "EXPANSION"

                # Triple confirmation: squeeze setup + SAR reversal + high vol
                if had_squeeze and sar_reversal:
                    signals.append(self._make(
                        HIGH_CONFIDENCE_ENTRY, direction.lower(), vol_ratio,
                        f"🚀 HIGH-CONFIDENCE ENTRY [{direction}] — "
                        f"BB Squeeze→Breakout + SAR reversal + vol={vol_ratio:.1f}×"
                        f"  (BW={bandwidth:.2f}%  Δ+{bw_change_pct:.0f}%  %B={pct_b:.2f})"
                        f"  Confidence: 95%",
                    ))
                else:
                    signals.append(self._make(
                        BB_EXPANSION, direction.lower(), vol_ratio,
                        f"🚀 BREAKOUT CONFIRMED [{direction}] - BB expanding + Volume"
                        f"  (BW={bandwidth:.2f}%  Δ+{bw_change_pct:.0f}%"
                        f"  %B={pct_b:.2f}  vol={vol_ratio:.1f}×)",
                    ))

            elif vol_ratio is not None and vol_ratio < VOL_FALSE_BREAK:
                # Low volume outside the bands → likely fakeout
                signals.append(self._make(
                    FALSE_BREAKOUT, direction.lower(), vol_ratio,
                    f"⚠️  FALSE BREAKOUT [{direction}] — Price broke BB but volume is low"
                    f"  (vol={vol_ratio:.1f}× < {VOL_FALSE_BREAK:.1f}×)  Avoid trading",
                ))

        # 3. STRONG TREND (price inside bands) ───────────────────────────────
        if not price_outside and bandwidth > self.trending_bw:
            if pct_b > TRENDING_PB_HIGH or pct_b < TRENDING_PB_LOW:
                market_state = "TRENDING"
                direction    = "UP" if pct_b > TRENDING_PB_HIGH else "DOWN"
                signals.append(self._make(
                    BB_TRENDING, direction.lower(), vol_ratio,
                    f"📈 STRONG TREND [{direction}] - BB wide, price riding band"
                    f"  (BW={bandwidth:.2f}%  %B={pct_b:.2f})",
                ))

        # 4. CONSOLIDATION ────────────────────────────────────────────────────
        if (
            not price_outside
            and is_contracting
            and CONSOL_PB_LOW < pct_b < CONSOL_PB_HIGH
            and vol_ratio is not None
            and self._prev_vol_ratio is not None
            and vol_ratio < self._prev_vol_ratio
        ):
            market_state = "CONSOLIDATION"
            signals.append(self._make(
                BB_CONSOLIDATION, None, vol_ratio,
                f"🔄 CONSOLIDATION - Wait for next move"
                f"  (BW={bandwidth:.2f}%↓  %B={pct_b:.2f}  vol={vol_ratio:.1f}×↓)",
            ))

        # ── update state ──────────────────────────────────────────────────────
        self._prev_bandwidth = bandwidth
        self._prev_vol_ratio  = vol_ratio

        # ── sort + return ─────────────────────────────────────────────────────
        signals.sort(key=lambda s: s["priority"])
        alert_strings = [s["message"] for s in signals]

        return {
            "bb_upper":      upper,
            "bb_middle":     middle,
            "bb_lower":      lower,
            "bb_bandwidth":  bandwidth,
            "bb_percent_b":  pct_b,
            "market_state":  market_state,
            "vol_ratio":     vol_ratio,
            "signals":       signals,
            "alert_strings": alert_strings,
        }

    # ── private ───────────────────────────────────────────────────────────────

    @staticmethod
    def _make(
        sig_type:  str,
        direction: Optional[str],
        vol_ratio: Optional[float],
        message:   str,
    ) -> dict:
        return {
            "type":      sig_type,
            "priority":  _PRIORITY.get(sig_type, 9),
            "direction": direction,
            "vol_ratio": vol_ratio,
            "message":   message,
        }


# ── console formatting ────────────────────────────────────────────────────────

# Maps market_state → banner character and emoji for console display
_STATE_BANNER: dict[str, tuple[str, str]] = {
    "SQUEEZE":       ("▓", "🔥"),
    "EXPANSION":     ("█", "🚀"),
    "TRENDING":      ("▒", "📈"),
    "CONSOLIDATION": ("░", "🔄"),
    "NORMAL":        (" ", "  "),
}

def print_bb_alerts(alert_strings: list[str]) -> None:
    """Print BB alert lines with a distinct ▒ separator."""
    if not alert_strings:
        return
    has_critical = any(
        s.startswith("🚀") or s.startswith("⚠️")
        for s in alert_strings
    )
    bar = ("▓" if has_critical else "░") * 62
    print(f"\n{bar}")
    for line in alert_strings:
        print(f"  {line}")
    print(f"{bar}\n")
