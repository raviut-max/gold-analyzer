#!/usr/bin/env python3
"""
Gold Price Scheduler
--------------------
Polls gold prices every INTERVAL seconds and runs the full analysis pipeline:

  Layers (in order of computation per tick):
    1. Candles   — 1-min GC=F OHLCV from yfinance → Parabolic SAR
    2. Price     — latest GC=F tick price + volume (yfinance fast_info)
    3. AlertMonitor enrich  — rolling volume averages (5m/30m/1hr)
    4. SignalEngine update  — 5 signal types + Trend Strength Score
    5. DB write  — gold_prices (price, vol, SAR, trend_score, extra)
                   gold_signals (one row per fired signal)
    6. Swissquote XAU/USD spot — price-only tick, separate DB row

  Alert tiers printed to console (highest priority first):
    Signal alerts  (SignalEngine):
      🚀 NEW TREND STARTED        — SAR reversal + vol ≥ 2.0×
      ⚠️  FALSE SIGNAL             — SAR reversal + vol ≤ 0.5×
      ⚠️  TREND WEAKENING          — new price extreme + vol < 0.8×
      🔄 SIDEWAYS MARKET           — ≥3 SAR flips/30min + vol < 1.0×
      📊 TREND SCORE               — shown when score ≥ 70 or < 30

    Basic alerts  (AlertMonitor):
      *** PRICE SPIKE              — |Δprice| > threshold
      *** HIGH VOLUME              — vol > N× rolling avg
      --- LOW  VOLUME              — vol < N× rolling avg

    SAR alerts   (SARMonitor):
      ^^^ SAR STRONG REVERSAL
      ??? SAR WEAK   REVERSAL
      ~~~ SAR REVERSAL

Usage:
    python scheduler.py                           # 20s forever
    python scheduler.py --interval 60 --limit 10
    python scheduler.py --spike 0.5 --volume-x 1.8 --low-volume-x 0.4
    python scheduler.py --sar-step 0.02 --sar-max 0.20
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers  import fetch_gold_yfinance, fetch_gold_spot_swissquote, fetch_gold_candles_yfinance
from analyzer  import store_price, store_signal
from alerts    import AlertMonitor, print_alerts, TIMEFRAMES
from indicators import SARMonitor
from signals   import SignalEngine, print_signal_alerts


# ── console helpers ───────────────────────────────────────────────────────────

def _vol_display(record: dict) -> str:
    """Compact volume + per-timeframe ratio string."""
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
    """Compact SAR status string."""
    if not sar_result:
        return ""
    rev = "  ← REVERSAL" if sar_result.get("sar_reversal") else ""
    return f"  SAR={sar_result['sar_value']:.4f} [{sar_result['sar_trend'].upper()}]{rev}"


def _score_display(trend_score: int) -> str:
    """Inline trend score with simple strength label."""
    if trend_score >= 70:
        label = "STRONG"
    elif trend_score < 30:
        label = "WEAK  "
    else:
        label = "NORMAL"
    return f"  score={trend_score:>3}/100 [{label}]"


# ── tick ──────────────────────────────────────────────────────────────────────

def run_tick(
    tick: int,
    monitor:       AlertMonitor,
    sar_monitor:   SARMonitor,
    signal_engine: SignalEngine,
) -> None:
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now_str} {'─'*22}")

    signal_alert_strings: list[str] = []
    basic_alerts:         list[str] = []

    # ── 1. 1-minute candles → Parabolic SAR (once per tick, shared) ──────────
    sar_result: dict | None = None
    try:
        candles    = fetch_gold_candles_yfinance()
        sar_result = sar_monitor.update(candles)
    except Exception as exc:
        print(f"  [candles     ] ERROR: {exc}", file=sys.stderr)

    # ── 2. yfinance GC=F price + volume ──────────────────────────────────────
    try:
        record = fetch_gold_yfinance()

        # rolling volume averages (baseline = previous ticks, not current)
        record = monitor.enrich(record)

        vol_ratio = (record.get("extra") or {}).get("vol_ratio_5min")

        # ── 3. signal engine (all 5 signal types + trend score) ───────────────
        sig_result = signal_engine.update(
            price      = record["price"],
            sar_result = sar_result,
            vol_ratio  = vol_ratio,
        )
        trend_score = sig_result["trend_score"]

        # ── 4. attach computed values to record for DB ────────────────────────
        if sar_result:
            record["sar_value"] = sar_result["sar_value"]
            record["sar_trend"] = sar_result["sar_trend"]
        record["trend_score"] = trend_score
        record.setdefault("extra", {}).update({
            "sar_reversal":   (sar_result or {}).get("sar_reversal", False),
            "trend_score":    trend_score,
            "trend_duration": sig_result["trend_duration"],
            "sar_flips_30m":  sig_result["sar_flips_30min"],
        })
        if sar_result:
            record["extra"]["sar_value"] = sar_result["sar_value"]
            record["extra"]["sar_trend"] = sar_result["sar_trend"]

        # ── 5a. persist price row ─────────────────────────────────────────────
        store_price(record)

        # ── 5b. persist each fired signal as its own row ──────────────────────
        ts = record["timestamp"]
        for sig in sig_result["signals"]:
            try:
                store_signal({
                    "timestamp":   ts,
                    "signal_type": sig["type"],
                    "direction":   sig.get("direction"),
                    "trend_score": trend_score,
                    "price":       record["price"],
                    "volume":      record.get("volume"),
                    "vol_ratio":   sig.get("vol_ratio"),
                    "sar_value":   record.get("sar_value"),
                    "detail":      {
                        k: v for k, v in sig.items()
                        if k not in ("message", "priority")
                    },
                })
            except Exception as exc:
                print(f"  [signal store] ERROR ({sig['type']}): {exc}", file=sys.stderr)

        # ── console output ────────────────────────────────────────────────────
        print(
            f"  [yfinance    ] {record['symbol']:<12}"
            f" → ${record['price']:.4f} USD"
            f"{_vol_display(record)}"
            f"{_sar_display(sar_result)}"
            f"{_score_display(trend_score)}"
        )

        # collect alerts (printed after Swissquote line)
        signal_alert_strings += sig_result["alert_strings"]
        basic_alerts          += monitor.check(record)
        if sar_result:
            basic_alerts += sar_monitor.get_alerts(sar_result, vol_ratio)

    except Exception as exc:
        print(f"  [yfinance    ] ERROR: {exc}", file=sys.stderr)

    # ── 6. Swissquote XAU/USD spot (price-only) ───────────────────────────────
    try:
        record_sq = fetch_gold_spot_swissquote()
        record_sq = monitor.enrich(record_sq)
        store_price(record_sq)
        print(
            f"  [swissquote  ] {record_sq['symbol']:<12}"
            f" → ${record_sq['price']:.4f} USD"
        )
        basic_alerts += monitor.check(record_sq)
    except Exception as exc:
        print(f"  [swissquote  ] ERROR: {exc}", file=sys.stderr)

    # ── print all alerts (signal tier first, then basic) ─────────────────────
    if signal_alert_strings:
        # determine trend_score safely (may not be set if yfinance failed)
        _score = locals().get("trend_score", 50)
        print_signal_alerts(signal_alert_strings, _score)
    print_alerts(basic_alerts)


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gold Price Scheduler — SAR + Volume-Price signals"
    )
    parser.add_argument("--interval",     type=int,   default=20,
                        help="Seconds between ticks (default: 20)")
    parser.add_argument("--limit",        type=int,   default=0,
                        help="Stop after N ticks (0 = run forever)")
    parser.add_argument("--spike",        type=float, default=1.0,
                        help="Price-spike threshold USD (default: 1.0)")
    parser.add_argument("--volume-x",     type=float, default=2.0, dest="volume_x",
                        help="High-volume multiplier (default: 2.0)")
    parser.add_argument("--low-volume-x", type=float, default=0.5, dest="low_volume_x",
                        help="Low-volume multiplier (default: 0.5)")
    parser.add_argument("--sar-step",     type=float, default=0.02, dest="sar_step",
                        help="SAR acceleration step (default: 0.02)")
    parser.add_argument("--sar-max",      type=float, default=0.20, dest="sar_max",
                        help="SAR max acceleration (default: 0.20)")
    args = parser.parse_args()

    monitor       = AlertMonitor(
        price_spike_threshold   = args.spike,
        volume_spike_multiplier = args.volume_x,
        volume_low_multiplier   = args.low_volume_x,
    )
    sar_monitor   = SARMonitor(step=args.sar_step, max_step=args.sar_max)
    signal_engine = SignalEngine()

    tf_info = "  |  ".join(f"{tf} ({w}t)" for tf, w in TIMEFRAMES.items())
    print("Gold Price Scheduler — Volume-Price Signal Engine")
    print(f"  Interval        : {args.interval}s")
    print(f"  Limit           : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources         : yfinance GC=F (price+vol+SAR) + Swissquote XAU/USD")
    print(f"  Vol timeframes  : {tf_info}")
    print(f"  SAR params      : step={args.sar_step}  max={args.sar_max}")
    print()
    print("  Signal thresholds:")
    print(f"    🚀 TREND START    : SAR reversal + vol ≥ {args.volume_x:.1f}×")
    print(f"    ⚠️  FALSE REVERSAL : SAR reversal + vol ≤ {args.low_volume_x:.1f}×")
    print(f"    ⚠️  EXHAUSTION     : new price extreme + vol < 0.8×")
    print(f"    🔄 SIDEWAYS       : ≥3 SAR flips/30min + vol < 1.0×")
    print(f"    📊 SCORE          : > 70 = Strong | < 30 = Weak")
    print()
    print("  Basic alert thresholds:")
    print(f"    Price spike     : |Δ| > ${args.spike:.2f}")
    print(f"    High volume     : vol > {args.volume_x:.1f}× rolling avg")
    print(f"    Low  volume     : vol < {args.low_volume_x:.1f}× rolling avg")
    print(f"\n  Press Ctrl+C to stop\n")

    tick = 1
    try:
        while True:
            run_tick(tick, monitor, sar_monitor, signal_engine)
            if args.limit and tick >= args.limit:
                print(f"\nReached limit of {args.limit} ticks. Done.")
                break
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nStopped after {tick} tick(s).")


if __name__ == "__main__":
    main()
