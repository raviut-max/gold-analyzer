#!/usr/bin/env python3
"""
Gold Price Scheduler — full indicator stack
--------------------------------------------
Polls gold prices every INTERVAL seconds and runs a three-layer analysis
pipeline per tick:

  Layer 1 — Candles  (shared, fetched once per tick)
    1-minute GC=F OHLCV from yfinance
    → Parabolic SAR  (SARMonitor)
    → Bollinger Bands (BBMonitor)

  Layer 2 — Price tick
    yfinance GC=F fast_info  →  price + volume
    AlertMonitor.enrich()    →  multi-timeframe rolling volume averages
    SignalEngine.update()    →  Volume-Price signals + Trend Strength Score

  Layer 3 — DB writes
    gold_prices  — price, volume, SAR, BB, trend_score, market_state, extra
    gold_signals — one row per fired signal (all layers)

  Swissquote XAU/USD — real-time spot price, stored separately (no indicators)

Alert tiers (printed highest priority first):
  ▓▓▓  BB alerts  (BBMonitor):
       🚀 HIGH-CONFIDENCE ENTRY   BB squeeze→breakout + SAR reversal + vol≥2×
       ⚠️  FALSE BREAKOUT          price breaks BB but vol < 1×
       🔥 BB SQUEEZE              bandwidth compressing — prepare
       🚀 BB EXPANSION / BREAKOUT confirmed with volume
       📈 STRONG TREND            BB wide, price riding band
       🔄 CONSOLIDATION           wait for next move

  ═══  Signal alerts  (SignalEngine):
       🚀 NEW TREND STARTED       SAR reversal + vol ≥ 2×
       ⚠️  FALSE SIGNAL            SAR reversal + vol ≤ 0.5×
       ⚠️  TREND WEAKENING         new price extreme + vol < 0.8×
       🔄 SIDEWAYS MARKET         ≥3 SAR flips/30min + vol < 1×
       📊 TREND SCORE             shown when score ≥70 or <30

  !!!  Basic alerts  (AlertMonitor):
       *** PRICE SPIKE / *** HIGH VOLUME / --- LOW VOLUME

Usage:
    python scheduler.py                            # 20s, forever
    python scheduler.py --interval 60 --limit 10
    python scheduler.py --spike 0.5 --volume-x 1.8
    python scheduler.py --sar-step 0.02 --sar-max 0.20
    python scheduler.py --bb-period 20 --bb-std 2.0
"""

import argparse
import sys
import time
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from fetchers   import fetch_gold_yfinance, fetch_gold_spot_swissquote, fetch_gold_candles_yfinance
from analyzer   import store_price, store_signal
from alerts     import AlertMonitor, print_alerts, TIMEFRAMES
from indicators import SARMonitor
from signals    import SignalEngine, print_signal_alerts
from bollinger  import BBMonitor, print_bb_alerts


# ── console helpers ───────────────────────────────────────────────────────────

def _vol_display(record: dict) -> str:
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
    if not sar_result:
        return ""
    rev = "  ← REV" if sar_result.get("sar_reversal") else ""
    return f"  SAR={sar_result['sar_value']:.2f}[{sar_result['sar_trend'].upper()}]{rev}"


def _bb_display(bb_result: dict | None) -> str:
    if not bb_result:
        return ""
    state = bb_result["market_state"]
    bw    = bb_result["bb_bandwidth"]
    pb    = bb_result["bb_percent_b"]
    icons = {
        "SQUEEZE":       "🔥",
        "EXPANSION":     "🚀",
        "TRENDING":      "📈",
        "CONSOLIDATION": "🔄",
        "NORMAL":        "  ",
    }
    icon = icons.get(state, "  ")
    return f"  {icon}BW={bw:.2f}% %B={pb:.2f} [{state}]"


def _score_display(trend_score: int) -> str:
    if trend_score >= 70:
        label = "STRONG"
    elif trend_score < 30:
        label = "WEAK  "
    else:
        label = "NORMAL"
    return f"  score={trend_score:>3}[{label}]"


# ── signal persistence helper ─────────────────────────────────────────────────

def _persist_signals(
    signals: list[dict],
    timestamp: str,
    price: float,
    volume: int | None,
    sar_value: float | None,
    trend_score: int | None = None,
) -> None:
    """Store a list of signal dicts to gold_signals, swallowing individual errors."""
    for sig in signals:
        try:
            store_signal({
                "timestamp":   timestamp,
                "signal_type": sig["type"],
                "direction":   sig.get("direction"),
                "trend_score": trend_score,
                "price":       price,
                "volume":      volume,
                "vol_ratio":   sig.get("vol_ratio"),
                "sar_value":   sar_value,
                "detail":      {
                    k: v for k, v in sig.items()
                    if k not in ("message", "priority")
                },
            })
        except Exception as exc:
            print(f"  [signal store] ERROR ({sig['type']}): {exc}", file=sys.stderr)


# ── tick ──────────────────────────────────────────────────────────────────────

def run_tick(
    tick:          int,
    monitor:       AlertMonitor,
    sar_monitor:   SARMonitor,
    bb_monitor:    BBMonitor,
    signal_engine: SignalEngine,
) -> None:
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"\n── Tick #{tick}  {now_str} {'─'*20}")

    bb_alert_strings:     list[str] = []
    signal_alert_strings: list[str] = []
    basic_alerts:         list[str] = []

    # ── Layer 1: candles → SAR + BB (once per tick) ───────────────────────────
    sar_result: dict | None = None
    bb_result:  dict | None = None
    try:
        candles    = fetch_gold_candles_yfinance()
        sar_result = sar_monitor.update(candles)
        bb_result  = bb_monitor.update(candles, sar_result)
    except Exception as exc:
        print(f"  [candles     ] ERROR: {exc}", file=sys.stderr)

    # ── Layer 2: yfinance price + volume ──────────────────────────────────────
    trend_score: int = 50
    try:
        record = fetch_gold_yfinance()
        record = monitor.enrich(record)

        vol_ratio   = (record.get("extra") or {}).get("vol_ratio_5min")
        sig_result  = signal_engine.update(
            price      = record["price"],
            sar_result = sar_result,
            vol_ratio  = vol_ratio,
        )
        trend_score = sig_result["trend_score"]

        # ── attach all computed values to record ──────────────────────────────
        if sar_result:
            record["sar_value"] = sar_result["sar_value"]
            record["sar_trend"] = sar_result["sar_trend"]
        if bb_result:
            for k in ("bb_upper", "bb_middle", "bb_lower", "bb_bandwidth", "bb_percent_b"):
                record[k] = bb_result[k]
            record["market_state"] = bb_result["market_state"]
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
        if bb_result:
            record["extra"]["bb_bandwidth"]  = bb_result["bb_bandwidth"]
            record["extra"]["bb_percent_b"]  = bb_result["bb_percent_b"]
            record["extra"]["market_state"]  = bb_result["market_state"]
            record["extra"]["bb_vol_ratio"]  = bb_result["vol_ratio"]

        # ── Layer 3a: persist price row ───────────────────────────────────────
        store_price(record)

        ts  = record["timestamp"]
        vol = record.get("volume")
        sv  = record.get("sar_value")

        # ── Layer 3b: persist BB signals ──────────────────────────────────────
        if bb_result:
            _persist_signals(bb_result["signals"], ts, record["price"], vol, sv, trend_score)

        # ── Layer 3c: persist SAR/Volume signals ──────────────────────────────
        _persist_signals(sig_result["signals"], ts, record["price"], vol, sv, trend_score)

        # ── console line ──────────────────────────────────────────────────────
        print(
            f"  [yfinance    ] {record['symbol']:<7}"
            f" ${record['price']:.2f}"
            f"{_vol_display(record)}"
            f"{_sar_display(sar_result)}"
            f"{_bb_display(bb_result)}"
            f"{_score_display(trend_score)}"
        )

        # ── collect alerts ────────────────────────────────────────────────────
        if bb_result:
            bb_alert_strings     += bb_result["alert_strings"]
        signal_alert_strings     += sig_result["alert_strings"]
        basic_alerts             += monitor.check(record)
        if sar_result:
            basic_alerts         += sar_monitor.get_alerts(sar_result, vol_ratio)

    except Exception as exc:
        print(f"  [yfinance    ] ERROR: {exc}", file=sys.stderr)

    # ── Swissquote XAU/USD spot (price only) ──────────────────────────────────
    try:
        record_sq = fetch_gold_spot_swissquote()
        record_sq = monitor.enrich(record_sq)
        store_price(record_sq)
        print(f"  [swissquote  ] {record_sq['symbol']:<7} ${record_sq['price']:.4f}")
        basic_alerts += monitor.check(record_sq)
    except Exception as exc:
        print(f"  [swissquote  ] ERROR: {exc}", file=sys.stderr)

    # ── print alerts (BB first → signal → basic) ──────────────────────────────
    print_bb_alerts(bb_alert_strings)
    if signal_alert_strings:
        print_signal_alerts(signal_alert_strings, trend_score)
    print_alerts(basic_alerts)


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gold Price Scheduler — SAR + BB + Volume-Price signals"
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
    parser.add_argument("--bb-period",     type=int,   default=20,   dest="bb_period",
                        help="Bollinger Bands period (default: 20)")
    parser.add_argument("--bb-std",        type=float, default=2.0,  dest="bb_std",
                        help="Bollinger Bands std multiplier (default: 2.0)")
    parser.add_argument("--bb-squeeze-bw", type=float, default=0.10, dest="bb_squeeze_bw",
                        help="Squeeze BW%% threshold (default: 0.10; use 2.0 for daily candles)")
    parser.add_argument("--bb-trend-bw",   type=float, default=0.35, dest="bb_trend_bw",
                        help="Strong-trend BW%% threshold (default: 0.35; use 4.0 for daily candles)")
    parser.add_argument("--bb-expand-pct", type=float, default=20.0, dest="bb_expand_pct",
                        help="BW%% relative growth to signal expansion (default: 20.0)")
    args = parser.parse_args()

    monitor       = AlertMonitor(
        price_spike_threshold   = args.spike,
        volume_spike_multiplier = args.volume_x,
        volume_low_multiplier   = args.low_volume_x,
    )
    sar_monitor   = SARMonitor(step=args.sar_step, max_step=args.sar_max)
    bb_monitor    = BBMonitor(
        period        = args.bb_period,
        std_mult      = args.bb_std,
        squeeze_bw    = args.bb_squeeze_bw,
        trending_bw   = args.bb_trend_bw,
        expansion_pct = args.bb_expand_pct,
        vol_breakout  = args.volume_x,   # reuse same high-vol threshold
    )
    signal_engine = SignalEngine()

    tf_info = "  |  ".join(f"{tf} ({w}t)" for tf, w in TIMEFRAMES.items())
    print("Gold Price Scheduler — SAR + Bollinger Bands + Volume-Price Signals")
    print(f"  Interval        : {args.interval}s")
    print(f"  Limit           : {'∞' if args.limit == 0 else args.limit} ticks")
    print(f"  Sources         : yfinance GC=F + Swissquote XAU/USD")
    print(f"  Vol timeframes  : {tf_info}")
    print(f"  SAR params      : step={args.sar_step}  max={args.sar_max}")
    print(f"  BB params       : period={args.bb_period}  std={args.bb_std}×"
          f"  squeeze≤{args.bb_squeeze_bw}%  trend>{args.bb_trend_bw}%"
          f"  expand>{args.bb_expand_pct:.0f}%")
    print()
    print("  BB thresholds:")
    print(f"    🔥 SQUEEZE        : BW ≤ {args.bb_squeeze_bw}%  +  vol ≤ 1.0×")
    print(f"    🚀 EXPANSION      : BW grows > {args.bb_expand_pct:.0f}%  +  vol ≥ {args.volume_x:.1f}×  +  price outside bands")
    print(f"    🚀 HIGH-CONFIDENCE: Squeeze→Breakout + SAR reversal + vol ≥ {args.volume_x:.1f}×")
    print(f"    ⚠️  FALSE BREAKOUT : price outside bands + vol < 1.0×")
    print(f"    📈 STRONG TREND   : BW > {args.bb_trend_bw}%  +  %B > 0.9 or < 0.1")
    print(f"    🔄 CONSOLIDATION  : BW↓ + 0.4 < %B < 0.6 + vol↓")
    print()
    print("  SAR / Volume-Price thresholds:")
    print(f"    🚀 TREND START    : SAR reversal + vol ≥ {args.volume_x:.1f}×")
    print(f"    ⚠️  FALSE REVERSAL : SAR reversal + vol ≤ {args.low_volume_x:.1f}×")
    print(f"    ⚠️  EXHAUSTION     : new extreme + vol < 0.8×")
    print(f"    🔄 SIDEWAYS       : ≥3 SAR flips/30min + vol < 1.0×")
    print(f"    📊 SCORE          : > 70 = Strong | < 30 = Weak")
    print(f"\n  Press Ctrl+C to stop\n")

    tick = 1
    try:
        while True:
            run_tick(tick, monitor, sar_monitor, bb_monitor, signal_engine)
            if args.limit and tick >= args.limit:
                print(f"\nReached limit of {args.limit} ticks. Done.")
                break
            tick += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\nStopped after {tick} tick(s).")


if __name__ == "__main__":
    main()
