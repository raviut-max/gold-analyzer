#!/usr/bin/env python3
"""
Gold Price Analyzer
-------------------
Fetches gold prices from yfinance and Finnhub, stores them in Supabase,
and prints a summary of recent price history.

Usage:
    python main.py [--fetch] [--analyze] [--hours 24]

Flags:
    --fetch    Fetch current prices and store in Supabase (default: True)
    --analyze  Print summary of recent prices     (default: True)
    --hours N  Hours of history to analyze        (default: 24)
"""

import argparse
import sys
from dotenv import load_dotenv

load_dotenv()

from fetchers import fetch_gold_yfinance, fetch_gold_spot_swissquote
from analyzer import store_price, fetch_recent, summarize


def main():
    parser = argparse.ArgumentParser(description="Gold Price Analyzer")
    parser.add_argument("--fetch", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--analyze", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()

    if args.fetch:
        print("Fetching gold prices...")

        try:
            record = fetch_gold_yfinance()
            print(f"[yfinance]  GC=F  → ${record['price']:.2f} USD")
            store_price(record)
        except Exception as exc:
            print(f"[yfinance] ERROR: {exc}", file=sys.stderr)

        try:
            record = fetch_gold_spot_swissquote()
            print(f"[swissquote] XAU/USD → ${record['price']:.4f} USD")
            store_price(record)
        except Exception as exc:
            print(f"[swissquote] ERROR: {exc}", file=sys.stderr)

    if args.analyze:
        print(f"\nAnalyzing last {args.hours}h of data...")
        df = fetch_recent(hours=args.hours)
        summarize(df)


if __name__ == "__main__":
    main()
