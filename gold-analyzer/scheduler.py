#!/usr/bin/env python3
"""
Gold Price Scheduler
--------------------
Polls gold prices every INTERVAL seconds and stores each tick in Supabase.

Sources:
  - yfinance  GC=F       Gold futures (near-spot, ~1 min lag during market hours)
  - Swissquote XAU/USD   Real-time bid/ask spot price, no key required

Usage:
    python scheduler.py              # default: 20-second interval, runs forever
    python scheduler.py --interval 60
    python scheduler.py --interval 20 --limit 10   # stop after 10 ticks
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers import fetch_gold_yfinance, fetch_gold_spot_swissquote
from analyzer import store_price


SOURCE_LABEL = {
    "yfinance":    ("yfinance",     "GC=F"),
    "swissquote":  ("swissquote",   "XAU/USD (spot)"),
}


def run_tick(tick: int) -> None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now} {'─'*30}")

    for label, fetcher in [("yfinance", fetch_gold_yfinance),
                            ("swissquote", fetch_gold_spot_swissquote)]:
        try:
            record = fetcher()
            print(f"  [{label:<12}] {record['symbol']:<12} → ${record['price']:.4f} USD")
            store_price(record)
        except Exception as exc:
            print(f"  [{label:<12}] ERROR: {exc}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gold Price Scheduler")
    parser.add_argument(
        "--interval", type=int, default=20,
        help="Seconds between fetches (default: 20)"
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="Stop after N ticks (0 = run forever)"
    )
    args = parser.parse_args()

    print(f"Gold Price Scheduler started")
    print(f"  Interval : {args.interval}s")
    print(f"  Limit    : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources  : yfinance GC=F + Swissquote XAU/USD (real-time spot)")
    print(f"  Press Ctrl+C to stop\n")

    tick = 1
    try:
        while True:
            run_tick(tick)
            if args.limit and tick >= args.limit:
                print(f"\nReached limit of {args.limit} ticks. Done.")
                break
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nStopped after {tick} tick(s).")


if __name__ == "__main__":
    main()
