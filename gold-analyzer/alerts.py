"""
Alert detection for gold price spikes and unusual volume.

AlertMonitor keeps lightweight in-memory state — no extra DB queries per tick.
Everything resets if the process restarts, which is fine for live monitoring.
"""

from collections import deque
from datetime import datetime
from typing import Optional


# ── tuneable thresholds ────────────────────────────────────────────────────────
PRICE_SPIKE_USD   = 1.0   # alert if price moves > $1 in one interval
VOLUME_SPIKE_X    = 2.0   # alert if volume > 2× the rolling average
VOLUME_WINDOW     = 30    # number of ticks to use for rolling volume average
# ──────────────────────────────────────────────────────────────────────────────


class AlertMonitor:
    """
    Tracks price and volume per source across ticks.
    Call .check(record) after each fetch to get any triggered alert strings.
    """

    def __init__(
        self,
        price_spike_threshold: float = PRICE_SPIKE_USD,
        volume_spike_multiplier: float = VOLUME_SPIKE_X,
        volume_window: int = VOLUME_WINDOW,
    ):
        self.price_spike_threshold = price_spike_threshold
        self.volume_spike_multiplier = volume_spike_multiplier
        self.volume_window = volume_window

        # {source: last_price}
        self._last_price: dict[str, float] = {}
        # {source: deque of recent volumes}
        self._volume_history: dict[str, deque] = {}

    # ── public ──────────────────────────────────────────────────────────────

    def check(self, record: dict) -> list[str]:
        """
        Evaluate a freshly-fetched record and return a (possibly empty) list
        of human-readable alert strings.
        """
        alerts: list[str] = []
        source = record["source"]
        price  = float(record["price"])
        volume: Optional[int] = record.get("volume")

        alerts += self._check_price_spike(source, price)
        if volume is not None:
            alerts += self._check_volume_spike(source, volume, record)

        # update state after checking so we compare consecutive ticks
        self._last_price[source] = price
        if volume is not None:
            hist = self._volume_history.setdefault(
                source, deque(maxlen=self.volume_window)
            )
            hist.append(volume)

        return alerts

    # ── private ─────────────────────────────────────────────────────────────

    def _check_price_spike(self, source: str, price: float) -> list[str]:
        if source not in self._last_price:
            return []
        last   = self._last_price[source]
        delta  = price - last
        if abs(delta) >= self.price_spike_threshold:
            direction = "UP  ▲" if delta > 0 else "DOWN ▼"
            return [
                f"*** PRICE SPIKE [{source}] "
                f"{last:.4f} → {price:.4f}  "
                f"({direction} ${abs(delta):.4f})"
            ]
        return []

    def _check_volume_spike(
        self, source: str, volume: int, record: dict
    ) -> list[str]:
        hist = self._volume_history.get(source)

        # use yfinance 3-month average as the baseline when available,
        # fall back to our own rolling average once we have enough ticks
        avg_volume_3m = (record.get("extra") or {}).get("avg_volume_3m") or 0

        if avg_volume_3m:
            baseline = avg_volume_3m
            baseline_label = "3-mo avg"
        elif hist and len(hist) >= 5:
            baseline = sum(hist) / len(hist)
            baseline_label = f"rolling {len(hist)}-tick avg"
        else:
            return []   # not enough data yet

        if baseline and volume >= baseline * self.volume_spike_multiplier:
            ratio = volume / baseline
            return [
                f"*** HIGH VOLUME  [{source}] "
                f"{volume:>12,} vs {baseline_label} {int(baseline):>12,}  "
                f"({ratio:.1f}×)"
            ]
        return []


def print_alerts(alerts: list[str]) -> None:
    """Print alert lines with a clear visual separator."""
    if not alerts:
        return
    bar = "!" * 60
    print(f"\n{bar}")
    for alert in alerts:
        print(f"  {alert}")
    print(f"{bar}\n")
