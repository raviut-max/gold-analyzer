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


def fetch_gold_finnhub() -> dict:
    """Fetch gold spot price from Finnhub (OANDA:XAU_USD)."""
    api_key = os.environ["FINNHUB_API_KEY"]
    symbol = "OANDA:XAU_USD"
    url = f"https://finnhub.io/api/v1/quote?symbol={symbol}&token={api_key}"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    price = data.get("c") or data.get("l")
    if not price:
        raise ValueError(f"No price returned from Finnhub for {symbol}: {data}")
    return {
        "source": "finnhub",
        "symbol": symbol,
        "price": float(price),
        "currency": "USD",
        "timestamp": datetime.utcnow().isoformat(),
        "extra": {
            "open": data.get("o"),
            "high": data.get("h"),
            "low": data.get("l"),
            "prev_close": data.get("pc"),
        },
    }
