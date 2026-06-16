#!/usr/bin/env python3
"""
Gold Price Scheduler
--------------------
Polls gold prices every INTERVAL seconds, computes Parabolic SAR from
1-minute candles, enriches records with multi-timeframe rolling volume
averages, stores everything in Supabase, and fires alerts for:

  Price alerts  (AlertMonitor):
    *** PRICE SPIKE      — |Δprice| > threshold between consecutive ticks
    *** HIGH VOLUME      — volume > N× rolling average (any timeframe)
    --- LOW  VOLUME      — volume < N× rolling average (any timeframe)

  SAR alerts  (SARMonitor):
    ^^^ SAR STRONG REVERSAL — trend flip + high volume (≥ 2.0×) → confirmed
    ??? SAR WEAK   REVERSAL — trend flip + low volume  (≤ 0.5×) → fakeout risk
    ~~~ SAR REVERSAL        — trend flip, volume in normal range

Sources:
  yfinance  GC=F     — futures price + volume + SAR (1-min candles)
  Swissquote XAU/USD — real-time spot bid/ask, no key required

DB columns written per yfinance row:
  price, volume, sar_value, sar_trend,
  extra → { vol_avg_5min, vol_avg_30min, vol_avg_1hr, vol_ratio_*, ... }

Usage:
    python scheduler.py                          # 20s interval, forever
    python scheduler.py --interval 60
    python scheduler.py --interval 20 --limit 5
    python scheduler.py --spike 0.50 --volume-x 1.8 --low-volume-x 0.4
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers import fetch_gold_yfinance, fetch_gold_spot_swissquote, fetch_gold_candles_yfinance
from analyzer import store_price
from alerts import AlertMonitor, print_alerts, TIMEFRAMES
from indicators import SARMonitor


# ── helpers ───────────────────────────────────────────────────────────────────

def _vol_ratio_5min(record: dict) -> float | None:
    """Pull the 5-minute volume ratio from an enriched record's extra."""
    return (record.get("extra") or {}).get("vol_ratio_5min")


def _vol_display(record: dict) -> str:
    """Build a compact inline volume + ratio string for console output."""
    vol = record.get("volume")
    if vol is None:
        return ""
    extra  = record.get("extra") or {}
    ratios = []
    for tf in TIMEFRAMES:
        r = extra.get(f"vol_ratio_{tf}")
        n = extra.get(f"vol_ticks_{tf}", 0)
        if r is not None and n >= 3:
            ratios.append(f"{tf}:{r:.1f}×")
    ratio_str = f"  [{', '.join(ratios)}]" if ratios else ""
    return f"  vol={vol:>10,}{ratio_str}"


def _sar_display(sar_result: dict | None) -> str:
    """Build a compact SAR status string for console output."""
    if not sar_result:
        return ""
    rev = " *** REVERSAL ***" if sar_result.get("sar_reversal") else ""
    return f"  SAR={sar_result['sar_value']:.4f} [{sar_result['sar_trend'].upper()}]{rev}"


# ── tick ─────────────────────────────────────────────────────────────────────

def run_tick(
    tick: int,
    monitor: AlertMonitor,
    sar_monitor: SARMonitor,
) -> None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now} {'─'*24}")

    all_alerts: list[str] = []

    # ── 1. fetch 1-minute candles and compute SAR (once per tick, shared) ──
    sar_result: dict | None = None
    try:
        candles   = fetch_gold_candles_yfinance()
        sar_result = sar_monitor.update(candles)
    except Exception as exc:
        print(f"  [SAR          ] candle fetch ERROR: {exc}", file=sys.stderr)

    # ── 2. yfinance tick (price + volume + SAR) ────────────────────────────
    try:
        record = fetch_gold_yfinance()

        # enrich with rolling volume averages (uses previous-tick baseline)
        record = monitor.enrich(record)

        # attach SAR to the record for DB storage
        if sar_result:
            record["sar_value"] = sar_result["sar_value"]
            record["sar_trend"] = sar_result["sar_trend"]
            record.setdefault("extra", {}).update({
                "sar_value":    sar_result["sar_value"],
                "sar_trend":    sar_result["sar_trend"],
                "sar_reversal": sar_result["sar_reversal"],
            })

        store_price(record)

        print(
            f"  [yfinance    ] {record['symbol']:<12}"
            f" → ${record['price']:.4f} USD"
            f"{_vol_display(record)}"
            f"{_sar_display(sar_result)}"
        )

        # volume + price alerts
        all_alerts += monitor.check(record)

        # SAR alerts (combine reversal with 5-min volume ratio)
        if sar_result:
            vol_ratio = _vol_ratio_5min(record)
            all_alerts += sar_monitor.get_alerts(sar_result, vol_ratio)

    except Exception as exc:
        print(f"  [yfinance    ] ERROR: {exc}", file=sys.stderr)

    # ── 3. Swissquote spot tick (price only, no volume / SAR) ──────────────
    try:
        record_sq = fetch_gold_spot_swissquote()
        record_sq = monitor.enrich(record_sq)
        store_price(record_sq)
        print(
            f"  [swissquote  ] {record_sq['symbol']:<12}"
            f" → ${record_sq['price']:.4f} USD"
        )
        all_alerts += monitor.check(record_sq)
    except Exception as exc:
        print(f"  [swissquote  ] ERROR: {exc}", file=sys.stderr)

    print_alerts(all_alerts)


# ── main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Gold Price Scheduler with SAR")
    parser.add_argument("--interval",     type=int,   default=20,
                        help="Seconds between fetches (default: 20)")
    parser.add_argument("--limit",        type=int,   default=0,
                        help="Stop after N ticks (0 = run forever)")
    parser.add_argument("--spike",        type=float, default=1.0,
                        help="Price-spike threshold in USD (default: 1.0)")
    parser.add_argument("--volume-x",     type=float, default=2.0,
                        dest="volume_x",
                        help="High-volume multiplier vs rolling avg (default: 2.0)")
    parser.add_argument("--low-volume-x", type=float, default=0.5,
                        dest="low_volume_x",
                        help="Low-volume multiplier vs rolling avg (default: 0.5)")
    parser.add_argument("--sar-step",     type=float, default=0.02,
                        dest="sar_step",
                        help="Parabolic SAR acceleration step (default: 0.02)")
    parser.add_argument("--sar-max",      type=float, default=0.20,
                        dest="sar_max",
                        help="Parabolic SAR max acceleration (default: 0.20)")
    args = parser.parse_args()

    monitor     = AlertMonitor(
        price_spike_threshold=args.spike,
        volume_spike_multiplier=args.volume_x,
        volume_low_multiplier=args.low_volume_x,
    )
    sar_monitor = SARMonitor(step=args.sar_step, max_step=args.sar_max)

    tf_info = "  |  ".join(f"{tf} ({w}t)" for tf, w in TIMEFRAMES.items())
    print("Gold Price Scheduler started")
    print(f"  Interval      : {args.interval}s")
    print(f"  Limit         : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources       : yfinance GC=F (price+vol+SAR) + Swissquote XAU/USD")
    print(f"  Vol timeframes: {tf_info}")
    print(f"  Price alert   : |Δ| > ${args.spike:.2f} per tick")
    print(f"  High-vol alert: volume > {args.volume_x:.1f}× any rolling avg")
    print(f"  Low-vol  alert: volume < {args.low_volume_x:.1f}× any rolling avg")
    print(f"  SAR params    : step={args.sar_step}  max={args.sar_max}")
    print(f"  SAR alerts    : STRONG(≥{args.volume_x:.1f}×)  WEAK(≤{args.low_volume_x:.1f}×)  REVERSAL")
    print(f"  Press Ctrl+C to stop\n")

    tick = 1
    try:
        while True:
            run_tick(tick, monitor, sar_monitor)
            if args.limit and tick >= args.limit:
                print(f"\nReached limit of {args.limit} ticks. Done.")
                break
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nStopped after {tick} tick(s).")


if __name__ == "__main__":
    main()
