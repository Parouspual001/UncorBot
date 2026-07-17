"""
SQLite database layer for ShopI Checker Telegram Bot.
Manages users, keys, and per-user stats.
"""

from __future__ import annotations

import sqlite3
import string
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "bot.db"


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(DB_PATH))
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT    DEFAULT '',
                first_name  TEXT    DEFAULT '',
                authorized_by INTEGER,
                key_used    TEXT    DEFAULT '',
                expires_at  TEXT,
                checks_done INTEGER DEFAULT 0,
                charged     INTEGER DEFAULT 0,
                approved    INTEGER DEFAULT 0,
                declined    INTEGER DEFAULT 0,
                proxy       TEXT    DEFAULT '',
                created_at  TEXT    DEFAULT (datetime('now')),
                active      INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS keys (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                key_value   TEXT    UNIQUE NOT NULL,
                days        INTEGER NOT NULL,
                created_by  INTEGER NOT NULL,
                created_at  TEXT    DEFAULT (datetime('now')),
                used_by     INTEGER,
                used_at     TEXT
            );
        """)


# ── Key helpers ──────────────────────────────────────────────────────────────

def _gen_key() -> str:
    chars = string.ascii_uppercase + string.digits
    return "-".join("".join(random.choices(chars, k=4)) for _ in range(4))


def create_key(days: int, created_by: int) -> str:
    key = _gen_key()
    with _conn() as c:
        c.execute(
            "INSERT INTO keys (key_value, days, created_by) VALUES (?, ?, ?)",
            (key, days, created_by),
        )
    return key


def get_key(key_value: str) -> sqlite3.Row | None:
    with _conn() as c:
        return c.execute(
            "SELECT * FROM keys WHERE key_value = ?", (key_value,)
        ).fetchone()


def use_key(key_value: str, user_id: int) -> dict[str, Any] | None:
    """Returns key row as dict if valid & unused, else None."""
    row = get_key(key_value)
    if not row or row["used_by"] is not None:
        return None
    with _conn() as c:
        c.execute(
            "UPDATE keys SET used_by=?, used_at=datetime('now') WHERE key_value=?",
            (user_id, key_value),
        )
    return dict(row)


def delete_key(key_value: str) -> bool:
    with _conn() as c:
        cur = c.execute(
            "DELETE FROM keys WHERE key_value=? AND used_by IS NULL", (key_value,)
        )
        return cur.rowcount > 0


def get_all_keys() -> list[sqlite3.Row]:
    with _conn() as c:
        return c.execute("SELECT * FROM keys ORDER BY created_at DESC").fetchall()


# ── User helpers ─────────────────────────────────────────────────────────────

def get_user(user_id: int) -> sqlite3.Row | None:
    with _conn() as c:
        return c.execute(
            "SELECT * FROM users WHERE user_id=?", (user_id,)
        ).fetchone()


def get_all_users() -> list[sqlite3.Row]:
    with _conn() as c:
        return c.execute(
            "SELECT * FROM users ORDER BY created_at DESC"
        ).fetchall()


def upsert_user(
    user_id: int,
    username: str,
    first_name: str,
    days: int,
    authorized_by: int,
    key_used: str = "",
) -> str:
    """Auth or re-auth a user. Returns the ISO expires_at string."""
    expires_at = (datetime.utcnow() + timedelta(days=days)).isoformat()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO users
                (user_id, username, first_name, authorized_by, key_used, expires_at, active)
            VALUES (?,?,?,?,?,?,1)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                first_name=excluded.first_name,
                authorized_by=excluded.authorized_by,
                key_used=excluded.key_used,
                expires_at=excluded.expires_at,
                active=1
            """,
            (user_id, username, first_name, authorized_by, key_used, expires_at),
        )
    return expires_at


def deauth_user(user_id: int) -> None:
    with _conn() as c:
        c.execute("UPDATE users SET active=0 WHERE user_id=?", (user_id,))


def is_authorized(user_id: int) -> bool:
    row = get_user(user_id)
    if not row or not row["active"]:
        return False
    if row["expires_at"]:
        try:
            if datetime.fromisoformat(row["expires_at"]) < datetime.utcnow():
                return False
        except ValueError:
            return False
    return True


def update_stats(user_id: int, result_status: str) -> None:
    col = {"charged": "charged", "approved": "approved"}.get(result_status, "declined")
    with _conn() as c:
        c.execute(
            f"UPDATE users SET checks_done=checks_done+1, {col}={col}+1 WHERE user_id=?",
            (user_id,),
        )


def set_proxy(user_id: int, proxy: str) -> None:
    """Save proxy for any user, including admin who may not have a users row."""
    with _conn() as c:
        c.execute(
            """
            INSERT INTO users (user_id, proxy, active)
            VALUES (?, ?, 1)
            ON CONFLICT(user_id) DO UPDATE SET proxy=excluded.proxy
            """,
            (user_id, proxy),
        )


def get_proxy(user_id: int) -> str:
    with _conn() as c:
        row = c.execute(
            "SELECT proxy FROM users WHERE user_id=?", (user_id,)
        ).fetchone()
    return (row["proxy"] or "") if row else ""


def add_days(user_id: int, days: int) -> bool:
    row = get_user(user_id)
    if not row:
        return False
    try:
        base = datetime.fromisoformat(row["expires_at"])
    except (TypeError, ValueError):
        base = datetime.utcnow()
    if base < datetime.utcnow():
        base = datetime.utcnow()
    new_exp = (base + timedelta(days=days)).isoformat()
    with _conn() as c:
        c.execute(
            "UPDATE users SET expires_at=?, active=1 WHERE user_id=?",
            (new_exp, user_id),
        )
    return True
