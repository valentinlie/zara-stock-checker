import secrets

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from config import DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME

DSN = f"host={DB_HOST} port={DB_PORT} user={DB_USER} password={DB_PASSWORD} dbname={DB_NAME}"


def get_connection():
    return psycopg.connect(DSN, row_factory=dict_row)


def init_db():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_items (
                id SERIAL PRIMARY KEY,
                url TEXT NOT NULL,
                name VARCHAR(500),
                size_to_check VARCHAR(100) NOT NULL,
                color VARCHAR(100),
                active BOOLEAN DEFAULT TRUE,
                in_stock BOOLEAN DEFAULT FALSE,
                in_stock_since TIMESTAMPTZ,
                last_in_stock_at TIMESTAMPTZ,
                last_status VARCHAR(50),
                last_checked_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        conn.execute(
            "ALTER TABLE zara_items ADD COLUMN IF NOT EXISTS in_stock_since TIMESTAMPTZ"
        )
        conn.execute("ALTER TABLE zara_items ADD COLUMN IF NOT EXISTS color VARCHAR(100)")
        conn.execute(
            "ALTER TABLE zara_items ADD COLUMN IF NOT EXISTS last_in_stock_at TIMESTAMPTZ"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_config (
                key VARCHAR(100) PRIMARY KEY,
                value VARCHAR(500) NOT NULL
            )
        """)
        conn.execute("""
            INSERT INTO zara_config (key, value) VALUES
                ('check_interval', '60')
            ON CONFLICT (key) DO NOTHING
        """)
        # Signs push messages; any 32 random bytes are a valid key. Browsers subscribe to
        # exactly this key, so it must never change.
        conn.execute(
            "INSERT INTO zara_config (key, value) VALUES ('vapid_private_key', %s) "
            "ON CONFLICT (key) DO NOTHING",
            (secrets.token_urlsafe(32),),
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_push_subscriptions (
                endpoint TEXT PRIMARY KEY,
                subscription JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_store (
                id INTEGER PRIMARY KEY,
                name VARCHAR(500) NOT NULL,
                url TEXT NOT NULL,
                latitude DOUBLE PRECISION NOT NULL,
                longitude DOUBLE PRECISION NOT NULL,
                pickup_allowed BOOLEAN,
                last_checked_at TIMESTAMPTZ
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_price_watch (
                url TEXT PRIMARY KEY,
                name VARCHAR(500),
                price INTEGER,
                reduced_at TIMESTAMPTZ,
                last_checked_at TIMESTAMPTZ
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_credentials (
                credential_id TEXT PRIMARY KEY,
                public_key BYTEA NOT NULL,
                sign_count BIGINT NOT NULL DEFAULT 0,
                transports VARCHAR(255),
                label VARCHAR(255),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_used_at TIMESTAMPTZ
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS zara_consumed_tokens (
                token_hash TEXT PRIMARY KEY,
                consumed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)


# ── Spent enrolment tokens ────────────────────────────────────────────────────

def token_consumed(token_hash: str) -> bool:
    with get_connection() as conn:
        return conn.execute(
            "SELECT 1 FROM zara_consumed_tokens WHERE token_hash = %s", (token_hash,)
        ).fetchone() is not None


def consume_token(token_hash: str):
    """Burn an enrolment token so the same link cannot be replayed."""
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO zara_consumed_tokens (token_hash) VALUES (%s)
               ON CONFLICT (token_hash) DO NOTHING""",
            (token_hash,),
        )


# ── WebAuthn credentials ──────────────────────────────────────────────────────

def get_credentials():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM zara_credentials ORDER BY created_at").fetchall()


def get_credential(credential_id: str):
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM zara_credentials WHERE credential_id = %s", (credential_id,)
        ).fetchone()


def add_credential(credential_id: str, public_key: bytes, sign_count: int,
                   transports: str | None, label: str | None):
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO zara_credentials
               (credential_id, public_key, sign_count, transports, label)
               VALUES (%s, %s, %s, %s, %s)""",
            (credential_id, public_key, sign_count, transports, label),
        )


def touch_credential(credential_id: str, sign_count: int):
    """Record a successful login: bump the replay counter and the last-used stamp."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE zara_credentials SET sign_count = %s, last_used_at = NOW() "
            "WHERE credential_id = %s",
            (sign_count, credential_id),
        )


def delete_credential(credential_id: str):
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_credentials WHERE credential_id = %s", (credential_id,))


# ── Push subscriptions ────────────────────────────────────────────────────────

def get_push_subscriptions() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("SELECT subscription FROM zara_push_subscriptions").fetchall()
    return [row["subscription"] for row in rows]


def add_push_subscription(subscription: dict):
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO zara_push_subscriptions (endpoint, subscription) VALUES (%s, %s)
               ON CONFLICT (endpoint) DO UPDATE SET subscription = EXCLUDED.subscription""",
            (subscription["endpoint"], Jsonb(subscription)),
        )


def delete_push_subscription(endpoint: str):
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_push_subscriptions WHERE endpoint = %s", (endpoint,))


# ── Items ─────────────────────────────────────────────────────────────────────

def get_all_items():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM zara_items ORDER BY id DESC").fetchall()


def get_active_items():
    with get_connection() as conn:
        return conn.execute("SELECT * FROM zara_items WHERE active = TRUE ORDER BY id").fetchall()


def add_item(url: str, size_to_check: str, color: str | None = None) -> int:
    from checker import normalize_zara_url
    url = normalize_zara_url(url.split("?")[0])
    with get_connection() as conn:
        return conn.execute(
            "INSERT INTO zara_items (url, size_to_check, color) VALUES (%s, %s, %s) RETURNING id",
            (url, size_to_check, color),
        ).fetchone()["id"]


def delete_item(item_id: int) -> bool:
    with get_connection() as conn:
        return conn.execute("DELETE FROM zara_items WHERE id = %s", (item_id,)).rowcount > 0


def set_item_active(item_id: int, active: bool) -> bool:
    with get_connection() as conn:
        return conn.execute(
            "UPDATE zara_items SET active = %s WHERE id = %s", (active, item_id)
        ).rowcount > 0


def update_item_status(item_id: int, name: str, in_stock: bool, last_status: str):
    """Store the result of a successful check; in_stock_since follows in_stock."""
    # Right-hand sides see the old row: last_in_stock_at is the previous check, if that was in stock.
    with get_connection() as conn:
        conn.execute(
            """UPDATE zara_items
               SET name = %s,
                   last_in_stock_at = CASE WHEN in_stock THEN last_checked_at ELSE last_in_stock_at END,
                   in_stock = %s,
                   in_stock_since = CASE WHEN %s THEN COALESCE(in_stock_since, NOW()) END,
                   last_status = %s,
                   last_checked_at = NOW()
               WHERE id = %s""",
            (name, in_stock, in_stock, last_status, item_id),
        )


def set_item_error(item_id: int, error: str):
    """A failed check says nothing about stock, so only the status changes."""
    with get_connection() as conn:
        conn.execute("UPDATE zara_items SET last_status = %s WHERE id = %s", (error, item_id))


# ── Store ─────────────────────────────────────────────────────────────────────

def get_store() -> dict | None:
    with get_connection() as conn:
        return conn.execute("SELECT * FROM zara_store").fetchone()


def set_store(store: dict):
    """Watch this store instead of any other. Saving the same one again keeps its status."""
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_store WHERE id <> %s", (store["id"],))
        conn.execute(
            """INSERT INTO zara_store (id, name, url, latitude, longitude)
               VALUES (%(id)s, %(name)s, %(url)s, %(latitude)s, %(longitude)s)
               ON CONFLICT (id) DO UPDATE
               SET name = EXCLUDED.name, url = EXCLUDED.url,
                   latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude""",
            store,
        )


def delete_store():
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_store")


def update_store_status(store_id: int, pickup_allowed: bool):
    with get_connection() as conn:
        conn.execute(
            "UPDATE zara_store SET pickup_allowed = %s, last_checked_at = NOW() WHERE id = %s",
            (pickup_allowed, store_id),
        )


# ── Price watch ───────────────────────────────────────────────────────────────

def get_price_watch() -> dict | None:
    with get_connection() as conn:
        return conn.execute("SELECT * FROM zara_price_watch").fetchone()


def set_price_watch(url: str):
    """Watch this article's price instead of any other. Saving the same one again keeps its price."""
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_price_watch WHERE url <> %s", (url,))
        conn.execute("INSERT INTO zara_price_watch (url) VALUES (%s) ON CONFLICT (url) DO NOTHING", (url,))


def delete_price_watch():
    with get_connection() as conn:
        conn.execute("DELETE FROM zara_price_watch")


def update_price(url: str, name: str, price: int):
    # Right-hand sides see the old row, so this compares with the previous price.
    with get_connection() as conn:
        conn.execute(
            """UPDATE zara_price_watch
               SET name = %s,
                   reduced_at = CASE WHEN %s < price THEN NOW() ELSE reduced_at END,
                   price = %s,
                   last_checked_at = NOW()
               WHERE url = %s""",
            (name, price, price, url),
        )


# ── Config ────────────────────────────────────────────────────────────────────

def get_config() -> dict[str, str]:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM zara_config").fetchall()
    return {row["key"]: row["value"] for row in rows}


def update_config(key: str, value: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO zara_config (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, value),
        )
