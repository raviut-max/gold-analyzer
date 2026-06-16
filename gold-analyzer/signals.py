"""
Volume-Price Relationship signal engine.

Detects 5 types of signals per tick and computes a Trend Strength Score (0-100).

Signal types (in priority order):
  TREND_START    (P1) — SAR reversal + vol ≥ 2.0×          🚀  best entry
  FALSE_REVERSAL (P2) — SAR reversal + vol ≤ 0.5×          ⚠️  do not trade
  EXHAUSTION     (P3) — new price extreme + vol < 0.8×      ⚠️  prepare to exit
  SIDEWAYS       (P4) — ≥3 SAR flips in 30 min + vol < 1.0× 🔄  avoid trading

Trend Strength Score components:
  SAR distance  (30%) — relative gap between price and SAR; wider = stronger
  Volume ratio  (40%) — vol_ratio_5min normalized to [0, 100]
  Trend duration(30%) — consecutive ticks in same direction, capped at MAX_TREND_TICKS

Usage per tick:
    result = signal_engine.update(price, sar_result, vol_ratio_5min)
    # result keys:
    #   signals         — list[dict]  (sorted by priority)
    #   trend_score     — int  0-100
    #   alert_strings   — list[str]  (formatted, highest priority first)
    #   sar_flips_30min — int
    #   trend_duration  — int
"""

from __future__ import annotations

import time
from collections import deque
from typing import Optional

# ── signal type constants ─────────────────────────────────────────────────────
TREND_START    = "TREND_START"
FALSE_REVERSAL = "FALSE_REVERSAL"
EXHAUSTION     = "EXHAUSTION"
SIDEWAYS       = "SIDEWAYS"

# ── detection thresholds ──────────────────────────────────────────────────────
VOL_TREND_START   = 2.0   # ≥ → TREND_START
VOL_FALSE_REV     = 0.5   # ≤ → FALSE_REVERSAL
VOL_EXHAUST       = 0.8   # < → EXHAUSTION divergence check
VOL_SIDEWAYS      = 1.0   # < → SIDEWAYS condition (paired with flip count)
SIDEWAYS_FLIPS    = 3     # SAR flips within SIDEWAYS_WINDOW → sideways
SIDEWAYS_WINDOW   = 1800  # seconds (30 min)

# ── trend strength score ──────────────────────────────────────────────────────
SAR_DIST_FULL_PCT = 0.5   # sar-to-price distance % that earns full SAR score
VOL_SCORE_MIN     = 0.5   # vol_ratio at which vol score = 0
VOL_SCORE_MAX     = 2.0   # vol_ratio at which vol score = 100
MAX_TREND_TICKS   = 30    # ticks for full duration score (100%)
SCORE_STRONG      = 70    # > this → "Strong trend (hold)"
SCORE_WEAK        = 30    # < this → "Weak trend (exit)"

# ── priority map ──────────────────────────────────────────────────────────────
_PRIORITY = {
    TREND_START:    1,
    FALSE_REVERSAL: 2,
    EXHAUSTION:     3,
    SIDEWAYS:       4,
}
# ─────────────────────────────────────────────────────────────────────────────


class SignalEngine:
    """
    Stateful Volume-Price Relationship signal detector.

    Internal state (all in-memory, reset on restart):
      _reversal_times  — timestamps of recent SAR reversals (30-min window)
      _price_window    — rolling price history (last 90 ticks) for exhaustion check
      _trend_direction — current SAR trend ("up" | "down" | None)
      _trend_duration  — consecutive ticks in _trend_direction
    """

    # minimum ticks before the trend score alert is surfaced (avoids startup noise)
    _MIN_SCORE_TICKS = 15

    def __init__(self) -> None:
        self._reversal_times: deque[float] = deque()
        self._price_window:   deque[float] = deque(maxlen=90)   # ~30 min at 20s
        self._trend_direction: Optional[str] = None
        self._trend_duration:  int = 0
        self._tick_count:      int = 0

    # ── public ───────────────────────────────────────────────────────────────

    def update(
        self,
        price: float,
        sar_result: Optional[dict],
        vol_ratio: Optional[float],
    ) -> dict:
        """
        Process one tick and return a result dict.

        Parameters:
          price      — current gold price
          sar_result — dict from SARMonitor.update() (may be None if no candles)
          vol_ratio  — vol_ratio_5min from AlertMonitor.enrich() (may be None at startup)
        """
        sar_trend    = (sar_result or {}).get("sar_trend")
        sar_value    = (sar_result or {}).get("sar_value")
        is_reversal  = (sar_result or {}).get("sar_reversal", False)
        now          = time.time()

        # ── update reversal history ──────────────────────────────────────────
        if is_reversal:
            self._reversal_times.append(now)
        # prune entries older than 30 min
        cutoff = now - SIDEWAYS_WINDOW
        while self._reversal_times and self._reversal_times[0] < cutoff:
            self._reversal_times.popleft()

        # ── update counters ──────────────────────────────────────────────────
        self._tick_count += 1
        self._price_window.append(price)

        # ── update trend duration counter ────────────────────────────────────
        if sar_trend and sar_trend == self._trend_direction:
            self._trend_duration += 1
        else:
            self._trend_direction = sar_trend
            self._trend_duration  = 1

        # ── detect signals ───────────────────────────────────────────────────
        signals: list[dict] = []

        if is_reversal:
            flips = len(self._reversal_times)          # includes the one we just added

            # 1. TREND_START — high volume confirms the reversal
            if vol_ratio is not None and vol_ratio >= VOL_TREND_START:
                signals.append(self._make(
                    TREND_START, sar_trend, vol_ratio,
                    f"🚀 NEW TREND STARTED - High volume confirms reversal "
                    f"[{(sar_trend or '').upper()}]  vol={vol_ratio:.1f}×",
                ))

            # 2. FALSE_REVERSAL — low volume, do not trade
            elif vol_ratio is not None and vol_ratio <= VOL_FALSE_REV:
                signals.append(self._make(
                    FALSE_REVERSAL, sar_trend, vol_ratio,
                    f"⚠️  FALSE SIGNAL - SAR reversed but volume is dry "
                    f"[{(sar_trend or '').upper()}]  vol={vol_ratio:.1f}×",
                ))

            # 4. SIDEWAYS — too many flips in 30 min with weak volume
            if (
                flips >= SIDEWAYS_FLIPS
                and vol_ratio is not None
                and vol_ratio < VOL_SIDEWAYS
            ):
                signals.append(self._make(
                    SIDEWAYS, None, vol_ratio,
                    f"🔄 SIDEWAYS MARKET - {flips} SAR flips in 30 min, "
                    f"vol={vol_ratio:.1f}× avg — avoid trading",
                ))

        # 3. EXHAUSTION — price makes new extreme but volume is falling
        exhaust = self._check_exhaustion(price, sar_trend, vol_ratio)
        if exhaust:
            signals.append(exhaust)

        # ── trend strength score ─────────────────────────────────────────────
        trend_score = self._compute_score(price, sar_value, vol_ratio)

        # ── build sorted output ──────────────────────────────────────────────
        signals.sort(key=lambda s: s["priority"])
        alert_strings = [s["message"] for s in signals]

        # append score line when it's noteworthy AND we have enough history
        if self._tick_count >= self._MIN_SCORE_TICKS:
            if trend_score >= SCORE_STRONG:
                alert_strings.append(
                    f"📊 TREND SCORE {trend_score:>3}/100 — STRONG TREND (hold position)"
                )
            elif trend_score < SCORE_WEAK:
                alert_strings.append(
                    f"📊 TREND SCORE {trend_score:>3}/100 — WEAK TREND (consider exit)"
                )

        return {
            "signals":         signals,
            "trend_score":     trend_score,
            "alert_strings":   alert_strings,
            "sar_flips_30min": len(self._reversal_times),
            "trend_duration":  self._trend_duration,
        }

    # ── private ──────────────────────────────────────────────────────────────

    @staticmethod
    def _make(
        sig_type: str,
        direction: Optional[str],
        vol_ratio: Optional[float],
        message: str,
    ) -> dict:
        return {
            "type":      sig_type,
            "priority":  _PRIORITY[sig_type],
            "direction": direction,
            "vol_ratio": vol_ratio,
            "message":   message,
        }

    def _check_exhaustion(
        self,
        price: float,
        sar_trend: Optional[str],
        vol_ratio: Optional[float],
    ) -> Optional[dict]:
        """
        Divergence signal: price makes a new high/low in trend direction
        but volume is falling below the exhaustion threshold.
        Requires at least 5 previous ticks in the price window.
        """
        if vol_ratio is None or vol_ratio >= VOL_EXHAUST:
            return None
        # price_window already has the current price appended; compare vs rest
        history = list(self._price_window)
        if len(history) < 5:
            return None
        prev = history[:-1]

        if sar_trend == "up" and price >= max(prev):
            return self._make(
                EXHAUSTION, "up", vol_ratio,
                f"⚠️  TREND WEAKENING - Price up ({price:.2f}) but volume down "
                f"({vol_ratio:.1f}× avg) — prepare to exit",
            )
        if sar_trend == "down" and price <= min(prev):
            return self._make(
                EXHAUSTION, "down", vol_ratio,
                f"⚠️  TREND WEAKENING - Price down ({price:.2f}) but volume down "
                f"({vol_ratio:.1f}× avg) — prepare to exit",
            )
        return None

    def _compute_score(
        self,
        price: float,
        sar_value: Optional[float],
        vol_ratio: Optional[float],
    ) -> int:
        """
        Trend Strength Score (0-100):
          30% — SAR distance from price
          40% — Volume ratio
          30% — Trend duration
        """
        # Component 1: SAR distance (30%)
        sar_score = 0.0
        if sar_value and price > 0:
            dist_pct = abs(price - sar_value) / price * 100
            sar_score = min(dist_pct / SAR_DIST_FULL_PCT, 1.0) * 100

        # Component 2: Volume ratio (40%)
        # 0.5× → 0,  2.0× → 100  (linear between VOL_SCORE_MIN and VOL_SCORE_MAX)
        vol_score = 0.0
        if vol_ratio is not None:
            span = VOL_SCORE_MAX - VOL_SCORE_MIN
            vol_score = min(max((vol_ratio - VOL_SCORE_MIN) / span, 0.0), 1.0) * 100

        # Component 3: Trend duration (30%)
        dur_score = min(self._trend_duration / MAX_TREND_TICKS, 1.0) * 100

        return round(0.30 * sar_score + 0.40 * vol_score + 0.30 * dur_score)


# ── console formatting ────────────────────────────────────────────────────────

def print_signal_alerts(alert_strings: list[str], trend_score: int) -> None:
    """
    Print signal alerts with a distinct banner.
    Uses '═' separators to visually distinguish from basic volume/price alerts.
    Only called when there are signal alerts to display.
    """
    if not alert_strings:
        return

    # Choose banner width and style based on highest-priority signal present
    has_critical = any(
        s.startswith("🚀") or s.startswith("⚠️")
        for s in alert_strings
    )
    bar = ("═" if has_critical else "─") * 62

    print(f"\n{bar}")
    for line in alert_strings:
        print(f"  {line}")
    print(f"{bar}\n")
