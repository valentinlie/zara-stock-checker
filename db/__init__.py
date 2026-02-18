import pymysql
import pymysql.cursors

from config import DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME

DB_CONFIG = {
    'host': DB_HOST,
    'port': DB_PORT,
    'user': DB_USER,
    'password': DB_PASSWORD,
    'database': DB_NAME,
    'charset': 'utf8mb4',
    'cursorclass': pymysql.cursors.DictCursor,
}


def get_connection():
    return pymysql.connect(**DB_CONFIG)


def init_db():
    # Create database first (connect without specifying a database)
    init_config = {k: v for k, v in DB_CONFIG.items() if k not in ('database', 'cursorclass')}
    conn = pymysql.connect(**init_config)
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{DB_CONFIG['database']}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()
    finally:
        conn.close()

    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS items (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    url VARCHAR(1000) NOT NULL,
                    store VARCHAR(50) NOT NULL,
                    size_to_check VARCHAR(50) NOT NULL DEFAULT '',
                    active BOOLEAN DEFAULT TRUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bot_config (
                    key_name VARCHAR(100) PRIMARY KEY,
                    value VARCHAR(500) NOT NULL
                ) ENGINE=InnoDB
            """)
            cursor.execute("""
                INSERT IGNORE INTO bot_config (key_name, value) VALUES
                ('sleep_min_seconds', '12'),
                ('sleep_max_seconds', '22'),
                ('ntfy_topic', '')
            """)
        conn.commit()
    finally:
        conn.close()


def get_active_items():
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM items WHERE active = TRUE ORDER BY id")
            return cursor.fetchall()
    finally:
        conn.close()


def get_all_items():
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM items ORDER BY id DESC")
            return cursor.fetchall()
    finally:
        conn.close()


def add_item(url, store, size_to_check):
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO items (url, store, size_to_check) VALUES (%s, %s, %s)",
                (url, store, size_to_check),
            )
            item_id = cursor.lastrowid
        conn.commit()
        return item_id
    finally:
        conn.close()


def delete_item(item_id):
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM items WHERE id = %s", (item_id,))
            deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def set_item_active(item_id, active):
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("UPDATE items SET active = %s WHERE id = %s", (active, item_id))
            updated = cursor.rowcount > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def get_config():
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT key_name, value FROM bot_config")
            rows = cursor.fetchall()
            return {row['key_name']: row['value'] for row in rows}
    finally:
        conn.close()


def update_config(key, value):
    conn = get_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO bot_config (key_name, value) VALUES (%s, %s) "
                "ON DUPLICATE KEY UPDATE value = %s",
                (key, value, value),
            )
        conn.commit()
    finally:
        conn.close()
