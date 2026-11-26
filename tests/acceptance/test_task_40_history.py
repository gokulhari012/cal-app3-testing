"""Acceptance tests for task #40 / REQ-002: SQLite calculation history (database.py).

These tests use the real ``database`` module API and real SQLite files in a
temporary directory, plus the Flask app factory for start-up behaviour.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing

import pytest

import app as app_module
import database

pytestmark = pytest.mark.acceptance

EXPECTED_COLUMNS = ["id", "expression", "result", "created_at"]


def _raw(db_path):
    return closing(sqlite3.connect(db_path))


def _tables(db_path):
    with _raw(db_path) as conn:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }


def _columns(db_path):
    with _raw(db_path) as conn:
        return [row[1] for row in conn.execute("PRAGMA table_info(history)").fetchall()]


def _count(db_path):
    with _raw(db_path) as conn:
        return conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]


# --- AC1: table is created if missing ---------------------------------------


def test_init_db_creates_history_table(db_path):
    assert not os.path.exists(db_path)
    database.init_db(db_path)
    assert os.path.exists(db_path)
    assert "history" in _tables(db_path)
    assert _columns(db_path) == EXPECTED_COLUMNS


def test_init_db_idempotent_preserves_rows(db_path):
    database.init_db(db_path)
    entry = database.add_entry(db_path, "1+1", "2")
    database.init_db(db_path)
    database.init_db(db_path)
    rows = database.get_history(db_path)
    assert rows == [entry]
    with _raw(db_path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_create_app_initialises_table_on_startup(db_path):
    application = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    assert application.config["DATABASE"] == db_path
    assert "history" in _tables(db_path)
    assert _columns(db_path) == EXPECTED_COLUMNS


# --- AC2: newest first, limited to 50 ---------------------------------------


def test_get_history_newest_first_limited_to_50(db_path):
    database.init_db(db_path)
    for i in range(55):
        database.add_entry(db_path, f"{i}+0", str(i))

    rows = database.get_history(db_path)
    assert len(rows) == 50
    ids = [row["id"] for row in rows]
    assert all(a > b for a, b in zip(ids, ids[1:]))
    assert rows[0]["result"] == "54"
    assert rows[0]["expression"] == "54+0"
    assert rows[-1]["result"] == "5"
    assert set(rows[0]) == set(EXPECTED_COLUMNS)

    three = database.get_history(db_path, limit=3)
    assert [row["result"] for row in three] == ["54", "53", "52"]


def test_get_history_non_positive_limit_returns_empty(db_path):
    database.init_db(db_path)
    for i in range(5):
        database.add_entry(db_path, f"{i}", str(i))
    assert database.get_history(db_path, limit=0) == []
    assert database.get_history(db_path, limit=-1) == []
    assert database.get_history(db_path, limit=-100) == []


def test_add_entry_returns_entry_shape(db_path):
    database.init_db(db_path)
    entry = database.add_entry(db_path, "2*3", "6")
    assert set(entry) == set(EXPECTED_COLUMNS)
    assert isinstance(entry["id"], int)
    assert entry["expression"] == "2*3"
    assert entry["result"] == "6"
    assert entry["created_at"].endswith("+00:00")
    assert database.get_history(db_path)[0] == entry


# --- AC3: clear_history empties the table ------------------------------------


def test_clear_history_empties_table(db_path):
    database.init_db(db_path)
    for i in range(4):
        database.add_entry(db_path, f"{i}*2", str(i * 2))
    assert _count(db_path) == 4
    assert database.clear_history(db_path) is None
    assert database.get_history(db_path) == []
    assert _count(db_path) == 0
    assert "history" in _tables(db_path)


def test_add_after_clear_is_newest(db_path):
    database.init_db(db_path)
    old_ids = [database.add_entry(db_path, f"{i}", str(i))["id"] for i in range(3)]
    database.clear_history(db_path)
    new = database.add_entry(db_path, "7-1", "6")
    rows = database.get_history(db_path)
    assert rows == [new]
    assert new["id"] > max(old_ids)


# --- AC4: data survives reopening the database file -------------------------


def test_data_survives_reopen(db_path):
    database.init_db(db_path)
    entries = [database.add_entry(db_path, f"{i}+1", str(i + 1)) for i in range(3)]
    expected = list(reversed(entries))

    with _raw(db_path) as conn:
        raw_rows = conn.execute(
            "SELECT id, expression, result, created_at FROM history ORDER BY id DESC"
        ).fetchall()
    assert [
        {"id": r[0], "expression": r[1], "result": r[2], "created_at": r[3]}
        for r in raw_rows
    ] == expected

    database.init_db(db_path)
    assert database.get_history(db_path) == expected


def test_data_survives_new_app_instance(db_path):
    app_a = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    entry = database.add_entry(app_a.config["DATABASE"], "9/3", "3")

    app_b = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    assert database.get_history(app_b.config["DATABASE"]) == [entry]


# --- Connection hygiene and parameterisation --------------------------------


def test_connections_closed_file_removable(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1+2", "3")
    database.get_history(db_path)
    database.clear_history(db_path)
    database.ping(db_path)
    os.remove(db_path)  # fails on Windows if a connection were left open
    assert not os.path.exists(db_path)


def test_injection_string_stored_literally(db_path):
    database.init_db(db_path)
    nasty = "1'); DROP TABLE history; --\""
    entry = database.add_entry(db_path, nasty, "x'; DELETE FROM history; --")
    assert "history" in _tables(db_path)
    rows = database.get_history(db_path)
    assert rows == [entry]
    assert rows[0]["expression"] == nasty
    assert rows[0]["result"] == "x'; DELETE FROM history; --"
