import os
import requests
import yfinance as yf
import pandas as pd
from datetime import datetime


def fetch_gold_yfinance() -> dict:
    """Fetch the latest gold futures price + volume via yfinance (GC=F)."""
    ticker = yf.Ticker("GC=F")
    info = ticker.fast_info
    price = float(info.last_price)
    volume = int(info.last_volume) if info.last_volume else 0
    avg_volume = int(info.three_month_average_volume) if info.three_month_average_volume else 0
    return {
        "source": "yfinance",
        "symbol": "GC=F",
        "price": price,
        "volume": volume,
        "currency": "USD",
        "timestamp": datetime.utcnow().isoformat(),
        "extra": {
            "avg_volume_3m": avg_volume,   # kept as reference; rolling avgs added by AlertMonitor
        },
    }


def fetch_gold_candles_yfinance(period: str = "1d", interval: str = "1m") -> pd.DataFrame:
    """
    Fetch recent OHLCV candles for GC=F (gold futures) from yfinance.
    Default: all 1-minute bars from the last trading day.
    Used as input to the Parabolic SAR calculation.
    """
    ticker = yf.Ticker("GC=F")
    df = ticker.history(period=period, interval=interval)
    return df


def fetch_gold_spot_swissquote() -> dict:
    """
    Fetch real-time gold spot bid/ask from Swissquote public feed.
    No API key required. Updates in real-time during market hours.
    Returns the mid-price ((bid + ask) / 2) for XAU/USD.
    """
    url = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    # Find the "prime" spread profile for the tightest mid-price
    profiles = data[0]["spreadProfilePrices"]
    profile = next((p for p in profiles if p["spreadProfile"] == "prime"), profiles[0])
    bid = float(profile["bid"])
    ask = float(bid + profile["askSpread"])
    mid = round((bid + ask) / 2, 4)

    return {
        "source": "swissquote",
        "symbol": "XAU/USD",
        "price": mid,
        "currency": "USD",
        "timestamp": datetime.utcnow().isoformat(),
        "extra": {
            "bid": bid,
            "ask": ask,
            "spread": profile["askSpread"],
            "note": "Real-time gold spot mid-price via Swissquote public feed",
        },
    }
