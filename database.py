"""SQLite helpers for the Student Calculator.

Every function takes the database path as its first argument and opens (and
closes) its own connection, so this module never depends on Flask. Closing
connections matters on Windows, where open handles lock the database file.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import List, Tuple

logger = logging.getLogger(__name__)

# Versioned, additive schema migrations: (version, SQL, version SQL). Append
# new entries for future schema changes; never edit or remove existing ones.
# PRAGMA statements cannot take bound parameters, so each migration carries a
# constant literal that records its version; no SQL is ever built at runtime.
MIGRATIONS: List[Tuple[int, str, str]] = [
    (
        1,
        "CREATE TABLE IF NOT EXISTS history ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " expression TEXT NOT NULL,"
        " result TEXT NOT NULL,"
        " created_at TEXT NOT NULL"
        ")",
        "PRAGMA user_version = 1",
    ),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]

DEFAULT_HISTORY_LIMIT = 50


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str) -> None:
    """Create the database file if needed and apply pending migrations.

    Idempotent and additive: existing data is never dropped or rewritten.
    """
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
        logger.info("Created database directory %s", parent)

    with closing(_connect(db_path)) as conn:
        current = int(conn.execute("PRAGMA user_version").fetchone()[0])
        for version, sql, version_sql in MIGRATIONS:
            if version <= current:
                continue
            with conn:
                conn.execute(sql)
                conn.execute(version_sql)
            logger.info("Applied database migration %d to %s", version, db_path)
            current = version
    logger.debug("Database %s is at schema version %d", db_path, current)


def ping(db_path: str) -> None:
    """Run a trivial query; raises ``sqlite3.Error`` if the DB is unusable."""
    with closing(_connect(db_path)) as conn:
        conn.execute("SELECT 1 FROM history LIMIT 1").fetchall()


def add_entry(db_path: str, expression: str, result: str) -> dict:
    """Insert a history entry and return it as a dict."""
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(_connect(db_path)) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO history (expression, result, created_at) VALUES (?, ?, ?)",
                (expression, result, created_at),
            )
            entry_id = cursor.lastrowid
    return {
        "id": entry_id,
        "expression": expression,
        "result": result,
        "created_at": created_at,
    }


def get_history(db_path: str, limit: int = DEFAULT_HISTORY_LIMIT) -> List[dict]:
    """Return up to ``limit`` history entries, newest first (``ORDER BY id DESC``).

    Negative limits are treated as 0 and return an empty list, because SQLite
    would otherwise read ``LIMIT -1`` as "no limit" (an unbounded read).
    """
    limit = max(0, int(limit))
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT id, expression, result, created_at FROM history"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def clear_history(db_path: str) -> None:
    """Delete all history entries."""
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute("DELETE FROM history")
    logger.info("Cleared calculation history")
