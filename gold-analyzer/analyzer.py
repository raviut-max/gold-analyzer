import os
import json
from datetime import datetime, timedelta
import pandas as pd
from db import get_client


def store_price(record: dict) -> None:
    """Insert a gold price record into Supabase."""
    client = get_client()
    payload = {
        "timestamp": record["timestamp"],
        "source": record["source"],
        "symbol": record["symbol"],
        "price": record["price"],
        "currency": record.get("currency", "USD"),
        "extra": record.get("extra") or {},
    }
    if record.get("volume") is not None:
        payload["volume"] = record["volume"]
    if record.get("sar_value") is not None:
        payload["sar_value"] = record["sar_value"]
    if record.get("sar_trend") is not None:
        payload["sar_trend"] = record["sar_trend"]
    client.table("gold_prices").insert(payload).execute()
    print(f"[{record['source']}] Stored {record['symbol']} @ {record['price']} USD")


def fetch_recent(hours: int = 24) -> pd.DataFrame:
    """Return gold prices from the last N hours as a DataFrame."""
    client = get_client()
    since = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
    result = (
        client.table("gold_prices")
        .select("*")
        .gte("timestamp", since)
        .order("timestamp", desc=False)
        .execute()
    )
    rows = result.data or []
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df["price"] = df["price"].astype(float)
    return df


def summarize(df: pd.DataFrame) -> None:
    """Print a quick statistical summary grouped by source."""
    if df.empty:
        print("No data available.")
        return
    print(f"\n{'='*50}")
    print(f"Gold Price Summary — last {len(df)} records")
    print(f"{'='*50}")
    for source, group in df.groupby("source"):
        print(f"\nSource: {source.upper()}")
        print(f"  Count  : {len(group)}")
        print(f"  Latest : {group['price'].iloc[-1]:.2f} USD")
        print(f"  Min    : {group['price'].min():.2f} USD")
        print(f"  Max    : {group['price'].max():.2f} USD")
        print(f"  Avg    : {group['price'].mean():.2f} USD")
        change = group['price'].iloc[-1] - group['price'].iloc[0]
        pct = (change / group['price'].iloc[0]) * 100
        print(f"  Change : {change:+.2f} USD ({pct:+.2f}%)")
    print(f"{'='*50}\n")
