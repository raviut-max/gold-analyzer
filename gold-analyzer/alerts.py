"""
Alert detection for gold price spikes and unusual volume.

Volume baselines use three rolling in-memory windows:
  - 5 min  (15 ticks at 20s interval)  — scalping baseline
  - 30 min (90 ticks)                  — intraday baseline
  - 1 hr   (180 ticks)                 — trend baseline

Averages are computed from actual ticks seen so far; a timeframe is only
active once it has ≥ MIN_TICKS_FOR_ALERT ticks (prevents false positives
at startup when the window is nearly empty).

AlertMonitor.enrich(record)  → enriches record["extra"] with rolling avgs
                                (call BEFORE store_price so DB gets them)
AlertMonitor.check(record)   → returns list[str] of triggered alerts
                                (call AFTER enrich; uses enriched extra)
"""

from collections import deque
from typing import Optional


# ── timeframe definitions ─────────────────────────────────────────────────────
TIMEFRAMES: dict[str, int] = {
    "5min":  15,    # 15 ticks × 20s = 5 min  — scalping
    "30min": 90,    # 90 ticks × 20s = 30 min — intraday
    "1hr":   180,   # 180 ticks × 20s = 1 hr  — trend
}

# minimum ticks collected before a timeframe's average is used for alerts
MIN_TICKS_FOR_ALERT = 3
# ──────────────────────────────────────────────────────────────────────────────

# ── tuneable defaults ─────────────────────────────────────────────────────────
PRICE_SPIKE_USD  = 1.0   # alert if |Δprice| > $1.00 per tick
VOLUME_SPIKE_X   = 2.0   # alert if volume > 2.0× any rolling average
VOLUME_LOW_X     = 0.5   # alert if volume < 0.5× any rolling average
# ──────────────────────────────────────────────────────────────────────────────


class AlertMonitor:
    """
    Stateful monitor for price spikes and multi-timeframe volume anomalies.

    Usage inside the polling loop (per record):
        record = monitor.enrich(record)   # 1. add rolling avgs to extra
        store_price(record)               # 2. persist with avgs in JSONB
        alerts = monitor.check(record)    # 3. check for spikes
        print_alerts(alerts)             # 4. print if any
    """

    def __init__(
        self,
        price_spike_threshold: float = PRICE_SPIKE_USD,
        volume_spike_multiplier: float = VOLUME_SPIKE_X,
        volume_low_multiplier: float = VOLUME_LOW_X,
    ):
        self.price_spike_threshold   = price_spike_threshold
        self.volume_spike_multiplier = volume_spike_multiplier
        self.volume_low_multiplier   = volume_low_multiplier

        # {source: last_price}
        self._last_price: dict[str, float] = {}
        # {source: {timeframe_label: deque[int]}}
        self._vol_history: dict[str, dict[str, deque]] = {}

    # ── public ──────────────────────────────────────────────────────────────

    def enrich(self, record: dict) -> dict:
        """
        Append current volume to every rolling window and embed the computed
        averages into record["extra"] so they are persisted to Supabase.

        Returns the (mutated) record.
        """
        source = record["source"]
        volume: Optional[int] = record.get("volume")
        if volume is None:
            return record

        self._ensure_history(source)

        # compute averages from PREVIOUS ticks BEFORE adding the current one
        # so spikes don't self-inflate their own baseline
        extra = dict(record.get("extra") or {})
        avgs: dict[str, object] = {}
        for tf, hist in self._vol_history[source].items():
            n = len(hist)
            avg = round(sum(hist) / n, 1) if n else 0
            avgs[f"vol_avg_{tf}"]   = avg
            avgs[f"vol_ticks_{tf}"] = n
            if avg:
                avgs[f"vol_ratio_{tf}"] = round(volume / avg, 2)
        extra.update(avgs)
        record["extra"] = extra

        # now append the current tick to history (after baseline is computed)
        for tf, hist in self._vol_history[source].items():
            hist.append(volume)

        return record

    def check(self, record: dict) -> list[str]:
        """
        Check the enriched record for price spikes and volume anomalies.
        Returns a (possibly empty) list of human-readable alert strings.
        Call after enrich() so the rolling averages are already in extra.
        """
        alerts: list[str] = []
        source = record["source"]
        price  = float(record["price"])
        volume: Optional[int] = record.get("volume")

        alerts += self._check_price_spike(source, price)
        if volume is not None:
            alerts += self._check_volume_spikes(source, volume, record)
            alerts += self._check_low_volume(source, volume, record)

        # update last price AFTER checking (compare consecutive ticks)
        self._last_price[source] = price
        return alerts

    # ── private ─────────────────────────────────────────────────────────────

    def _ensure_history(self, source: str) -> None:
        if source not in self._vol_history:
            self._vol_history[source] = {
                tf: deque(maxlen=window)
                for tf, window in TIMEFRAMES.items()
            }

    def _check_price_spike(self, source: str, price: float) -> list[str]:
        if source not in self._last_price:
            return []
        last  = self._last_price[source]
        delta = price - last
        if abs(delta) >= self.price_spike_threshold:
            direction = "UP   ▲" if delta > 0 else "DOWN ▼"
            return [
                f"*** PRICE SPIKE  [{source}] "
                f"{last:.4f} → {price:.4f}  "
                f"({direction} ${abs(delta):.4f})"
            ]
        return []

    def _check_volume_spikes(
        self, source: str, volume: int, record: dict
    ) -> list[str]:
        alerts: list[str] = []
        extra  = record.get("extra") or {}

        for tf in TIMEFRAMES:
            avg   = extra.get(f"vol_avg_{tf}", 0)
            ticks = extra.get(f"vol_ticks_{tf}", 0)
            if ticks < MIN_TICKS_FOR_ALERT or not avg:
                continue
            if volume >= avg * self.volume_spike_multiplier:
                ratio = volume / avg
                alerts.append(
                    f"*** HIGH VOLUME  [{source}] [{tf:>5}] "
                    f"{volume:>10,}  vs avg {int(avg):>10,}  "
                    f"({ratio:.1f}×)"
                )
        return alerts

    def _check_low_volume(
        self, source: str, volume: int, record: dict
    ) -> list[str]:
        alerts: list[str] = []
        extra  = record.get("extra") or {}

        for tf in TIMEFRAMES:
            avg   = extra.get(f"vol_avg_{tf}", 0)
            ticks = extra.get(f"vol_ticks_{tf}", 0)
            if ticks < MIN_TICKS_FOR_ALERT or not avg:
                continue
            if volume <= avg * self.volume_low_multiplier:
                ratio = volume / avg
                alerts.append(
                    f"--- LOW  VOLUME  [{source}] [{tf:>5}] "
                    f"{volume:>10,}  vs avg {int(avg):>10,}  "
                    f"({ratio:.1f}×)"
                )
        return alerts


def print_alerts(alerts: list[str]) -> None:
    """Print alert lines with a clear visual separator."""
    if not alerts:
        return
    bar = "!" * 62
    print(f"\n{bar}")
    for alert in alerts:
        print(f"  {alert}")
    print(f"{bar}\n")
