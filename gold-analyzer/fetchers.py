import os
import requests
import yfinance as yf
from datetime import datetime


def fetch_gold_yfinance() -> dict:
    """Fetch the latest gold spot price via yfinance (GC=F futures)."""
    ticker = yf.Ticker("GC=F")
    info = ticker.fast_info
    price = info.last_price
    return {
        "source": "yfinance",
        "symbol": "GC=F",
        "price": float(price),
        "currency": "USD",
        "timestamp": datetime.utcnow().isoformat(),
        "extra": {"market_cap": None},
    }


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
