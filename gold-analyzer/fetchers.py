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


def fetch_gold_spot_coinbase() -> dict:
    """Fetch gold spot price from Coinbase public API (XAU-USD). No key required."""
    url = "https://api.coinbase.com/v2/prices/XAU-USD/spot"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()["data"]
    price = float(data["amount"])
    return {
        "source": "coinbase",
        "symbol": "XAU-USD",
        "price": price,
        "currency": "USD",
        "timestamp": datetime.utcnow().isoformat(),
        "extra": {"note": "Gold spot rate XAU/USD via Coinbase"},
    }
