import os
from supabase import create_client, Client

def get_client() -> Client:
    url = os.environ["SUPABASE_URL"]
    key = os.environ.get("SUPABASE_SERVICE_KEY") or os.environ["SUPABASE_KEY"]
    return create_client(url, key)


def ensure_table(client: Client) -> None:
    """
    Ensure the gold_prices table exists in Supabase.
    Run this SQL in the Supabase SQL editor if the table is missing:

    CREATE TABLE IF NOT EXISTS gold_prices (
        id BIGSERIAL PRIMARY KEY,
        timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        source TEXT NOT NULL,
        symbol TEXT NOT NULL,
        price NUMERIC(12, 4) NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        extra JSONB
    );
    """
    pass
