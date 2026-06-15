#!/usr/bin/env python3
"""
Gold Price Scheduler
--------------------
Polls gold prices every INTERVAL seconds, stores each tick in Supabase,
and triggers alerts for price spikes and unusual volume.

Sources:
  - yfinance  GC=F       Gold futures + volume (near-spot, ~1 min lag)
  - Swissquote XAU/USD   Real-time bid/ask spot price, no key required

Alerts (printed to stdout):
  - *** PRICE SPIKE  — price moves > $1.00 between consecutive ticks
  - *** HIGH VOLUME  — session volume > 2× the 3-month average

Usage:
    python scheduler.py                        # 20-second interval, forever
    python scheduler.py --interval 60
    python scheduler.py --interval 20 --limit 10   # stop after 10 ticks
    python scheduler.py --spike 2.0 --volume-x 3.0  # custom thresholds
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers import fetch_gold_yfinance, fetch_gold_spot_swissquote
from analyzer import store_price
from alerts import AlertMonitor, print_alerts


def run_tick(tick: int, monitor: AlertMonitor) -> None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now} {'─'*28}")

    all_alerts: list[str] = []

    for label, fetcher in [
        ("yfinance",    fetch_gold_yfinance),
        ("swissquote",  fetch_gold_spot_swissquote),
    ]:
        try:
            record = fetcher()
            vol_str = ""
            if record.get("volume") is not None:
                ratio = (record.get("extra") or {}).get("volume_ratio")
                ratio_str = f"  ratio={ratio:.2f}×" if ratio else ""
                vol_str = f"  vol={record['volume']:>10,}{ratio_str}"
            print(
                f"  [{label:<12}] {record['symbol']:<12} "
                f"→ ${record['price']:.4f} USD{vol_str}"
            )
            store_price(record)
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
    parser.add_argument("--volume-x",  type=float, default=2.0,
                        dest="volume_x",
                        help="Volume-spike multiplier vs avg (default: 2.0)")
    args = parser.parse_args()

    monitor = AlertMonitor(
        price_spike_threshold=args.spike,
        volume_spike_multiplier=args.volume_x,
    )

    print("Gold Price Scheduler started")
    print(f"  Interval      : {args.interval}s")
    print(f"  Limit         : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources       : yfinance GC=F (+ volume) + Swissquote XAU/USD")
    print(f"  Price alert   : Δ > ${args.spike:.2f} per tick")
    print(f"  Volume alert  : volume > {args.volume_x:.1f}× 3-month average")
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
