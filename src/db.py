from datetime import timedelta

import psycopg
from psycopg.rows import dict_row

from config import DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME

DSN = f"host={DB_HOST} port={DB_PORT} user={DB_USER} password={DB_PASSWORD} dbname={DB_NAME}"


def get_connection():
    return psycopg.connect(DSN, row_factory=dict_row)


def init_db():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS zara_items (
                    id SERIAL PRIMARY KEY,
                    url TEXT NOT NULL,
                    name VARCHAR(500),
                    size_to_check VARCHAR(100) NOT NULL,
                    active BOOLEAN DEFAULT TRUE,
                    in_stock BOOLEAN DEFAULT FALSE,
                    in_stock_since TIMESTAMPTZ,
                    last_status VARCHAR(50),
                    last_checked_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)
            cur.execute(
                "ALTER TABLE zara_items ADD COLUMN IF NOT EXISTS in_stock_since TIMESTAMPTZ"
            )
            cur.execute("""
                CREATE TABLE IF NOT EXISTS zara_config (
                    key VARCHAR(100) PRIMARY KEY,
                    value VARCHAR(500) NOT NULL
                )
            """)
            cur.execute("""
                INSERT INTO zara_config (key, value) VALUES
                    ('check_interval', '60')
                ON CONFLICT (key) DO NOTHING
            """)
            cur.execute("""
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
            cur.execute("""
                CREATE TABLE IF NOT EXISTS zara_consumed_tokens (
                    token_hash TEXT PRIMARY KEY,
                    consumed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
        conn.commit()
    finally:
        conn.close()


# ── Spent enrolment tokens ────────────────────────────────────────────────────

def token_consumed(token_hash: str) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM zara_consumed_tokens WHERE token_hash = %s", (token_hash,))
            return cur.fetchone() is not None
    finally:
        conn.close()


def consume_token(token_hash: str):
    """Burn an enrolment token so the same link cannot be replayed."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO zara_consumed_tokens (token_hash) VALUES (%s)
                   ON CONFLICT (token_hash) DO NOTHING""",
                (token_hash,),
            )
        conn.commit()
    finally:
        conn.close()


# ── WebAuthn credentials ──────────────────────────────────────────────────────

def get_credentials():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM zara_credentials ORDER BY created_at")
            return cur.fetchall()
    finally:
        conn.close()


def get_credential(credential_id: str):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM zara_credentials WHERE credential_id = %s", (credential_id,)
            )
            return cur.fetchone()
    finally:
        conn.close()


def add_credential(credential_id: str, public_key: bytes, sign_count: int,
                   transports: str | None, label: str | None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO zara_credentials
                   (credential_id, public_key, sign_count, transports, label)
                   VALUES (%s, %s, %s, %s, %s)""",
                (credential_id, public_key, sign_count, transports, label),
            )
        conn.commit()
    finally:
        conn.close()


def touch_credential(credential_id: str, sign_count: int):
    """Record a successful login: bump the replay counter and the last-used stamp."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE zara_credentials SET sign_count = %s, last_used_at = NOW() "
                "WHERE credential_id = %s",
                (sign_count, credential_id),
            )
        conn.commit()
    finally:
        conn.close()


def delete_credential(credential_id: str):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM zara_credentials WHERE credential_id = %s", (credential_id,))
        conn.commit()
    finally:
        conn.close()


def get_all_items():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM zara_items ORDER BY id DESC")
            return cur.fetchall()
    finally:
        conn.close()


def get_active_items():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM zara_items WHERE active = TRUE ORDER BY id")
            return cur.fetchall()
    finally:
        conn.close()


def add_item(url: str, size_to_check: str) -> int:
    from checker import normalize_zara_url
    url = normalize_zara_url(url.split("?")[0])
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO zara_items (url, size_to_check) VALUES (%s, %s) RETURNING id",
                (url, size_to_check),
            )
            item_id = cur.fetchone()["id"]
        conn.commit()
        return item_id
    finally:
        conn.close()


def delete_item(item_id: int) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM zara_items WHERE id = %s", (item_id,))
            deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def set_item_active(item_id: int, active: bool) -> bool:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE zara_items SET active = %s WHERE id = %s", (active, item_id))
            updated = cur.rowcount > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def update_item_status(item_id: int, name: str | None, in_stock: bool, last_status: str):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE zara_items
                   SET name = COALESCE(%s, name),
                       in_stock = %s,
                       last_status = %s,
                       last_checked_at = NOW()
                   WHERE id = %s""",
                (name, in_stock, last_status, item_id),
            )
        conn.commit()
    finally:
        conn.close()


def mark_in_stock_since(item_id: int):
    """Rising edge: record when the item became available."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE zara_items SET in_stock_since = NOW() WHERE id = %s",
                (item_id,),
            )
        conn.commit()
    finally:
        conn.close()


def clear_in_stock_since(item_id: int) -> timedelta | None:
    """Falling edge: clear the timestamp and return how long it was in stock."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                # RETURNING sees the *new* row, so read the old timestamp
                # through a self-join — otherwise the duration is always NULL.
                """UPDATE zara_items AS z
                   SET in_stock_since = NULL
                   FROM zara_items AS old
                   WHERE z.id = old.id AND z.id = %s
                   RETURNING NOW() - old.in_stock_since AS duration""",
                (item_id,),
            )
            row = cur.fetchone()
        conn.commit()
        return row["duration"] if row else None
    finally:
        conn.close()


def get_config() -> dict[str, str]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT key, value FROM zara_config")
            return {row["key"]: row["value"] for row in cur.fetchall()}
    finally:
        conn.close()


def update_config(key: str, value: str):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO zara_config (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, value),
            )
        conn.commit()
    finally:
        conn.close()
