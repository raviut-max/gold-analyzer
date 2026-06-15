#!/usr/bin/env python3
"""
Gold Price Scheduler
--------------------
Polls gold prices every INTERVAL seconds, enriches each record with
multi-timeframe rolling volume averages, stores in Supabase, and
triggers alerts for price spikes and unusual volume.

Sources:
  - yfinance  GC=F       Gold futures + volume (near-spot, ~1 min lag)
  - Swissquote XAU/USD   Real-time bid/ask spot price, no key required

Volume baselines (all stored in extra JSONB per record):
  - 5 min  / 15 ticks  — vol_avg_5min,  vol_ticks_5min,  vol_ratio_5min
  - 30 min / 90 ticks  — vol_avg_30min, vol_ticks_30min, vol_ratio_30min
  - 1 hr  / 180 ticks  — vol_avg_1hr,   vol_ticks_1hr,   vol_ratio_1hr

Alerts (printed to stdout):
  *** PRICE SPIKE  — |Δprice| > threshold between consecutive ticks
  *** HIGH VOLUME  — volume > N× the rolling average for any timeframe

Usage:
    python scheduler.py                         # 20-second interval, forever
    python scheduler.py --interval 60
    python scheduler.py --interval 20 --limit 5
    python scheduler.py --spike 0.50 --volume-x 3.0
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers import fetch_gold_yfinance, fetch_gold_spot_swissquote
from analyzer import store_price
from alerts import AlertMonitor, print_alerts, TIMEFRAMES


def run_tick(tick: int, monitor: AlertMonitor) -> None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now} {'─'*26}")

    all_alerts: list[str] = []

    for label, fetcher in [
        ("yfinance",   fetch_gold_yfinance),
        ("swissquote", fetch_gold_spot_swissquote),
    ]:
        try:
            record = fetcher()

            # 1. enrich with rolling volume averages (updates in-memory history)
            record = monitor.enrich(record)

            # 2. persist to Supabase (extra now contains all rolling avgs)
            store_price(record)

            # 3. build display line
            vol_parts = ""
            if record.get("volume") is not None:
                extra = record.get("extra") or {}
                vol_parts = f"  vol={record['volume']:>10,}"
                ratios = []
                for tf in TIMEFRAMES:
                    r = extra.get(f"vol_ratio_{tf}")
                    n = extra.get(f"vol_ticks_{tf}", 0)
                    if r is not None and n >= 3:
                        ratios.append(f"{tf}:{r:.1f}×")
                if ratios:
                    vol_parts += f"  [{', '.join(ratios)}]"

            print(
                f"  [{label:<12}] {record['symbol']:<12} "
                f"→ ${record['price']:.4f} USD{vol_parts}"
            )

            # 4. check for alerts (uses enriched extra)
            all_alerts += monitor.check(record)

        except Exception as exc:
            print(f"  [{label:<12}] ERROR: {exc}", file=sys.stderr)

    print_alerts(all_alerts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gold Price Scheduler")
    parser.add_argument("--interval",  type=int,   default=20,
                        help="Seconds between fetches (default: 20)")
    parser.add_argument("--limit",     type=int,   default=0,
                        help="Stop after N ticks (0 = run forever)")
    parser.add_argument("--spike",     type=float, default=1.0,
                        help="Price-spike threshold in USD (default: 1.0)")
    parser.add_argument("--volume-x",   type=float, default=2.0,
                        dest="volume_x",
                        help="Volume-spike multiplier vs rolling avg (default: 2.0)")
    parser.add_argument("--low-volume-x", type=float, default=0.5,
                        dest="low_volume_x",
                        help="Low-volume multiplier vs rolling avg (default: 0.5)")
    args = parser.parse_args()

    monitor = AlertMonitor(
        price_spike_threshold=args.spike,
        volume_spike_multiplier=args.volume_x,
        volume_low_multiplier=args.low_volume_x,
    )

    tf_info = "  |  ".join(
        f"{tf} ({w} ticks)" for tf, w in TIMEFRAMES.items()
    )
    print("Gold Price Scheduler started")
    print(f"  Interval      : {args.interval}s")
    print(f"  Limit         : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources       : yfinance GC=F (+ volume) + Swissquote XAU/USD")
    print(f"  Vol timeframes: {tf_info}")
    print(f"  Price alert   : |Δ| > ${args.spike:.2f} per tick")
    print(f"  High-vol alert: volume > {args.volume_x:.1f}× any rolling avg")
    print(f"  Low-vol alert : volume < {args.low_volume_x:.1f}× any rolling avg")
    print(f"  Press Ctrl+C to stop\n")

    tick = 1
    try:
        while True:
            run_tick(tick, monitor)
            if args.limit and tick >= args.limit:
                print(f"\nReached limit of {args.limit} ticks. Done.")
                break
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nStopped after {tick} tick(s).")


if __name__ == "__main__":
    main()
