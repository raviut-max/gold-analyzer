"""
Parabolic SAR indicator with multi-timeframe signal classification.

parabolic_sar()  — pure function; OHLC arrays → (sar_values, trends)
SARMonitor       — stateful wrapper; detects reversals per tick and classifies
                   signal strength using current volume ratio from AlertMonitor.

Signal types:
  STRONG_REVERSAL  — SAR trend flip + volume > 2.0× rolling avg  (confirmed move)
  WEAK_REVERSAL    — SAR trend flip + volume < 0.5× rolling avg  (possible fakeout)
  REVERSAL         — SAR trend flip, volume in normal range       (unconfirmed)
"""

import pandas as pd
from typing import Optional

# ── SAR parameters ────────────────────────────────────────────────────────────
SAR_STEP     = 0.02
SAR_MAX_STEP = 0.20

# ── signal classification thresholds ─────────────────────────────────────────
VOLUME_HIGH_RATIO = 2.0   # > this → STRONG_REVERSAL
VOLUME_LOW_RATIO  = 0.5   # < this → WEAK_REVERSAL

STRONG_REVERSAL = "STRONG_REVERSAL"
WEAK_REVERSAL   = "WEAK_REVERSAL"
REVERSAL        = "REVERSAL"
# ──────────────────────────────────────────────────────────────────────────────


def parabolic_sar(
    highs: list[float],
    lows: list[float],
    step: float = SAR_STEP,
    max_step: float = SAR_MAX_STEP,
) -> tuple[list[float], list[int]]:
    """
    Compute Parabolic SAR for a price series.

    Returns:
        sar_values — SAR price for each bar
        trends     — 1 = uptrend, -1 = downtrend

    Requires at least 3 data points for a meaningful result.
    """
    n = len(highs)
    if n < 2:
        return [], []

    sar   = [0.0] * n
    trend = [0]   * n

    # Seed the first bar: determine initial trend from first two candles
    if highs[1] >= highs[0]:
        trend[0] = 1
        sar[0]   = lows[0]
        ep       = highs[0]
    else:
        trend[0] = -1
        sar[0]   = highs[0]
        ep       = lows[0]

    af = step

    for i in range(1, n):
        prev_trend = trend[i - 1]
        prev_sar   = sar[i - 1]

        if prev_trend == 1:                         # ── uptrend ──
            new_sar = prev_sar + af * (ep - prev_sar)
            # SAR must not exceed the two most recent lows
            new_sar = min(new_sar, lows[i - 1])
            if i >= 2:
                new_sar = min(new_sar, lows[i - 2])

            if lows[i] <= new_sar:                  # reversal → downtrend
                trend[i] = -1
                sar[i]   = ep
                ep       = lows[i]
                af       = step
            else:
                trend[i] = 1
                sar[i]   = new_sar
                if highs[i] > ep:
                    ep = highs[i]
                    af = min(af + step, max_step)

        else:                                       # ── downtrend ──
            new_sar = prev_sar + af * (ep - prev_sar)
            # SAR must not fall below the two most recent highs
            new_sar = max(new_sar, highs[i - 1])
            if i >= 2:
                new_sar = max(new_sar, highs[i - 2])

            if highs[i] >= new_sar:                 # reversal → uptrend
                trend[i] = 1
                sar[i]   = ep
                ep       = highs[i]
                af       = step
            else:
                trend[i] = -1
                sar[i]   = new_sar
                if lows[i] < ep:
                    ep = lows[i]
                    af = min(af + step, max_step)

    return sar, trend


class SARMonitor:
    """
    Stateful Parabolic SAR monitor.

    Call update(df) each tick with the latest 1-minute candle DataFrame to get
    the current SAR value, trend direction, and whether a reversal just occurred.
    Then call get_alerts(sar_result, volume_ratio) to obtain alert strings.
    """

    def __init__(self, step: float = SAR_STEP, max_step: float = SAR_MAX_STEP):
        self.step     = step
        self.max_step = max_step
        self._prev_trend: Optional[int] = None

    # ── public ──────────────────────────────────────────────────────────────

    def update(self, df: pd.DataFrame) -> Optional[dict]:
        """
        Compute SAR from a candle DataFrame with columns High, Low, Close.
        Returns a result dict, or None if the DataFrame is too short.

        Result keys:
          sar_value   — current SAR price (float)
          sar_trend   — "up" or "down"
          sar_reversal — True if trend just flipped vs previous call
        """
        if df is None or len(df) < 5:
            return None

        highs = df["High"].tolist()
        lows  = df["Low"].tolist()

        sar_values, trends = parabolic_sar(highs, lows, self.step, self.max_step)
        if not sar_values:
            return None

        current_sar   = sar_values[-1]
        current_trend = trends[-1]
        trend_label   = "up" if current_trend == 1 else "down"

        reversal = (
            self._prev_trend is not None
            and self._prev_trend != current_trend
        )
        self._prev_trend = current_trend

        return {
            "sar_value":   round(current_sar, 4),
            "sar_trend":   trend_label,
            "sar_reversal": reversal,
        }

    def get_alerts(
        self,
        sar_result: dict,
        volume_ratio: Optional[float] = None,
    ) -> list[str]:
        """
        Return alert strings for a reversal tick.
        volume_ratio is vol_ratio_5min from AlertMonitor enrichment.
        """
        if not sar_result or not sar_result.get("sar_reversal"):
            return []

        signal    = self._classify(volume_ratio)
        trend     = sar_result["sar_trend"]
        sar_val   = sar_result["sar_value"]
        direction = "UP  ▲" if trend == "up" else "DOWN ▼"

        if signal == STRONG_REVERSAL:
            prefix = "^^^ SAR STRONG REVERSAL"
            detail = f"vol {volume_ratio:.1f}× avg — HIGH volume confirms move"
        elif signal == WEAK_REVERSAL:
            prefix = "??? SAR WEAK   REVERSAL"
            detail = f"vol {volume_ratio:.1f}× avg — LOW volume, possible fakeout"
        else:
            vol_str = f"{volume_ratio:.1f}×" if volume_ratio else "n/a"
            prefix = "~~~ SAR REVERSAL       "
            detail = f"vol {vol_str} avg — volume in normal range"

        return [
            f"{prefix}  [{direction}]  SAR={sar_val:.4f}  ({detail})"
        ]

    # ── private ─────────────────────────────────────────────────────────────

    def _classify(self, volume_ratio: Optional[float]) -> str:
        if volume_ratio is None:
            return REVERSAL
        if volume_ratio >= VOLUME_HIGH_RATIO:
            return STRONG_REVERSAL
        if volume_ratio <= VOLUME_LOW_RATIO:
            return WEAK_REVERSAL
        return REVERSAL
