# Gold Price Analyzer

Fetches live gold prices from **yfinance** (GC=F futures) and **Finnhub** (XAU/USD),
stores them in a **Supabase** PostgreSQL table, and prints statistical summaries.

## Project Structure

```
gold-analyzer/
├── main.py          # Entry point — fetch + analyze
├── fetchers.py      # yfinance + Finnhub data fetchers
├── analyzer.py      # Supabase write & price summary logic
├── db.py            # Supabase client helper
├── setup_db.sql     # SQL to create the gold_prices table
├── requirements.txt # Python dependencies
└── .env.example     # Environment variable template
```

## Setup

### 1. Create the Supabase table

Open your Supabase project → SQL Editor, and run `setup_db.sql`.

### 2. Set environment secrets

Configure the following in Replit Secrets (or a local `.env` file):

| Variable | Description |
|---|---|
| `SUPABASE_URL` | Your Supabase project URL |
| `SUPABASE_KEY` | Your Supabase anon/service key |
| `FINNHUB_API_KEY` | Your Finnhub API key (free tier works) |

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Run

```bash
# Fetch prices + show 24h summary (default)
python main.py

# Only fetch and store, no summary
python main.py --no-analyze

# Only print summary for last 48h
python main.py --no-fetch --hours 48
```

## Supabase Table Schema

| Column | Type | Description |
|---|---|---|
| `id` | bigserial | Primary key |
| `timestamp` | timestamptz | When the price was fetched |
| `source` | text | `yfinance` or `finnhub` |
| `symbol` | text | Ticker symbol |
| `price` | numeric(12,4) | Gold price in USD |
| `currency` | text | Always `USD` |
| `extra` | jsonb | Additional fields (OHLC, etc.) |
