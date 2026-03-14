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
                    last_status VARCHAR(50),
                    last_checked_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS zara_config (
                    key VARCHAR(100) PRIMARY KEY,
                    value VARCHAR(500) NOT NULL
                )
            """)
            cur.execute("""
                INSERT INTO zara_config (key, value) VALUES
                    ('check_interval', '60'),
                    ('ntfy_topic', '')
                ON CONFLICT (key) DO NOTHING
            """)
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
