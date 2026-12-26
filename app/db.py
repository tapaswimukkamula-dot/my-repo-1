"""SQLite database initialization and connection management with WAL mode."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    phone TEXT,
    dietary_preference TEXT NOT NULL DEFAULT 'Vegetarian',
    allergens_json TEXT NOT NULL DEFAULT '[]',
    default_budget REAL NOT NULL DEFAULT 600.0,
    voice_language TEXT NOT NULL DEFAULT 'en-IN',
    favorite_cuisines_json TEXT NOT NULL DEFAULT '[]',
    favorite_restaurants_json TEXT NOT NULL DEFAULT '[]',
    preferred_items_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS addresses (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    label TEXT NOT NULL,
    line1 TEXT NOT NULL,
    area TEXT NOT NULL,
    city TEXT NOT NULL,
    pincode TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    cuisine TEXT NOT NULL,
    cuisines_json TEXT NOT NULL,
    area TEXT NOT NULL,
    description TEXT NOT NULL,
    rating REAL NOT NULL,
    avg_cost_for_two REAL NOT NULL,
    is_pure_veg INTEGER NOT NULL DEFAULT 0,
    supports_jain INTEGER NOT NULL DEFAULT 0,
    is_open INTEGER NOT NULL DEFAULT 1,
    open_hours TEXT NOT NULL,
    prep_time_minutes INTEGER NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    image_emoji TEXT NOT NULL DEFAULT '🍽️'
);

CREATE TABLE IF NOT EXISTS menu_items (
    id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    price REAL NOT NULL,
    is_veg INTEGER NOT NULL,
    is_jain INTEGER NOT NULL DEFAULT 0,
    ingredients_json TEXT,
    allergens_json TEXT,
    allergen_info_known INTEGER NOT NULL DEFAULT 1,
    prep_time_minutes INTEGER NOT NULL,
    available INTEGER NOT NULL DEFAULT 1,
    rating REAL NOT NULL DEFAULT 4.2,
    tags_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cart_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    special_instructions TEXT NOT NULL DEFAULT '',
    acknowledge_unknown_allergens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, item_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id),
    FOREIGN KEY (item_id) REFERENCES menu_items (id)
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    restaurant_id TEXT NOT NULL,
    restaurant_name TEXT NOT NULL,
    status TEXT NOT NULL,
    items_json TEXT NOT NULL,
    subtotal REAL NOT NULL,
    delivery_fee REAL NOT NULL,
    gst REAL NOT NULL,
    total REAL NOT NULL,
    delivery_address TEXT NOT NULL,
    delivery_note TEXT NOT NULL DEFAULT '',
    distance_km REAL NOT NULL,
    prep_time_minutes INTEGER NOT NULL,
    travel_time_minutes INTEGER NOT NULL,
    eta_minutes INTEGER NOT NULL,
    high_value_confirmed INTEGER NOT NULL DEFAULT 0,
    unknown_allergen_acknowledged INTEGER NOT NULL DEFAULT 0,
    timeline_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT 'New Conversation',
    state_json TEXT NOT NULL DEFAULT '{}',
    history_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_addresses_user ON addresses (user_id);
CREATE INDEX IF NOT EXISTS idx_menu_restaurant ON menu_items (restaurant_id);
CREATE INDEX IF NOT EXISTS idx_cart_user ON cart_items (user_id);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders (user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders (status);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON agent_sessions (user_id);
"""


_CURRENT_DB_PATH: str | None = None


def set_db_path(path: str) -> None:
    """Override database path (primarily for isolated tests and evals)."""
    global _CURRENT_DB_PATH
    _CURRENT_DB_PATH = path


def get_db_path() -> str:
    return _CURRENT_DB_PATH or settings.database_path


def _connect() -> sqlite3.Connection:
    db_path = Path(get_db_path())
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _run_migrations(conn: sqlite3.Connection) -> None:
    """Safely add newly introduced columns on existing SQLite databases."""
    user_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    for col, ddl in [
        ("favorite_cuisines_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("favorite_restaurants_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("preferred_items_json", "TEXT NOT NULL DEFAULT '[]'"),
    ]:
        if col not in user_cols:
            conn.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")

    sess_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(agent_sessions)").fetchall()
    }
    if "title" not in sess_cols:
        conn.execute(
            "ALTER TABLE agent_sessions ADD COLUMN title TEXT NOT NULL DEFAULT 'New Conversation'"
        )


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(SCHEMA_SQL)
        _run_migrations(conn)
