"""Task #40 / REQ-002: extra unit, edge-case and regression tests for the
SQLite history module. Every test uses an isolated temporary database."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing

import pytest

import app as app_module
import config
import database


def _query(db_path, sql, params=()):
    with closing(sqlite3.connect(db_path)) as conn:
        return conn.execute(sql, params).fetchall()


def _insert_raw(db_path, expression, result, created_at):
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                "INSERT INTO history (expression, result, created_at) VALUES (?, ?, ?)",
                (expression, result, created_at),
            )


# --- AC1: table created if missing -----------------------------------------


def test_init_db_creates_table_in_existing_empty_file(db_path):
    open(db_path, "wb").close()
    assert os.path.getsize(db_path) == 0
    database.init_db(db_path)
    assert _query(
        db_path, "SELECT name FROM sqlite_master WHERE type='table' AND name='history'"
    ) == [("history",)]


def test_init_db_adds_history_to_db_with_other_tables(db_path):
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute("CREATE TABLE other (x INTEGER)")
            conn.execute("INSERT INTO other (x) VALUES (?)", (7,))
    database.init_db(db_path)
    names = {r[0] for r in _query(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"history", "other"} <= names
    assert _query(db_path, "SELECT x FROM other") == [(7,)]


def test_history_columns_are_not_null(db_path):
    database.init_db(db_path)
    info = {row[1]: row for row in _query(db_path, "PRAGMA table_info(history)")}
    assert info["id"][5] == 1  # primary key
    for col in ("expression", "result", "created_at"):
        assert info[col][3] == 1, col  # notnull


def test_default_database_path_is_calculator_db():
    assert os.path.basename(config.DEFAULT_DB_PATH) == "calculator.db"
    assert config.load_config({})["DATABASE"] == config.DEFAULT_DB_PATH


def test_create_app_creates_table_at_configured_path(tmp_path):
    path = str(tmp_path / "sub" / "hist.db")
    application = app_module.create_app({"TESTING": True, "DATABASE": path})
    assert application.config["DATABASE"] == path
    database.ping(path)  # raises if the table is missing


# --- AC2: newest first, limit 50 -------------------------------------------


def test_default_limit_is_50():
    assert database.DEFAULT_HISTORY_LIMIT == 50


@pytest.mark.parametrize("count, expected", [(0, 0), (1, 1), (49, 49), (50, 50), (51, 50)])
def test_default_limit_boundaries(db_path, count, expected):
    database.init_db(db_path)
    for i in range(count):
        database.add_entry(db_path, str(i), str(i))
    rows = database.get_history(db_path)
    assert len(rows) == expected
    if count:
        assert rows[0]["result"] == str(count - 1)


def test_order_is_by_id_not_created_at(db_path):
    """ORDER BY id DESC: insertion order wins even if timestamps disagree."""
    database.init_db(db_path)
    _insert_raw(db_path, "a", "1", "2030-01-01T00:00:00+00:00")
    _insert_raw(db_path, "b", "2", "2000-01-01T00:00:00+00:00")
    _insert_raw(db_path, "c", "3", "2015-01-01T00:00:00+00:00")
    assert [r["expression"] for r in database.get_history(db_path)] == ["c", "b", "a"]


def test_limit_larger_than_rows_returns_all(db_path):
    database.init_db(db_path)
    for i in range(3):
        database.add_entry(db_path, str(i), str(i))
    assert [r["result"] for r in database.get_history(db_path, limit=1000)] == ["2", "1", "0"]


def test_limit_one_returns_latest(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1+1", "2")
    latest = database.add_entry(db_path, "2+2", "4")
    assert database.get_history(db_path, limit=1) == [latest]


@pytest.mark.parametrize("bad_limit", [-1, -2, -50])
def test_negative_limit_is_not_unbounded(db_path, bad_limit):
    """Regression: SQLite treats LIMIT -1 as no limit; the module must not."""
    database.init_db(db_path)
    for i in range(60):
        database.add_entry(db_path, str(i), str(i))
    assert database.get_history(db_path, limit=bad_limit) == []


def test_numeric_string_limit_is_coerced(db_path):
    database.init_db(db_path)
    for i in range(5):
        database.add_entry(db_path, str(i), str(i))
    assert len(database.get_history(db_path, limit="2")) == 2


def test_get_history_returns_plain_dicts(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1", "1")
    rows = database.get_history(db_path)
    assert type(rows) is list
    assert type(rows[0]) is dict


def test_ids_strictly_increase(db_path):
    database.init_db(db_path)
    ids = [database.add_entry(db_path, str(i), str(i))["id"] for i in range(10)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 10


# --- AC3: clear_history ----------------------------------------------------


def test_clear_on_empty_table_is_noop(db_path):
    database.init_db(db_path)
    database.clear_history(db_path)
    database.clear_history(db_path)
    assert database.get_history(db_path) == []
    assert _query(db_path, "SELECT COUNT(*) FROM history") == [(0,)]


def test_clear_removes_more_than_limit_rows(db_path):
    database.init_db(db_path)
    for i in range(75):
        database.add_entry(db_path, str(i), str(i))
    database.clear_history(db_path)
    assert _query(db_path, "SELECT COUNT(*) FROM history") == [(0,)]


def test_clear_keeps_schema_and_other_tables(db_path):
    database.init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute("CREATE TABLE keep (x INTEGER)")
            conn.execute("INSERT INTO keep (x) VALUES (?)", (1,))
    database.add_entry(db_path, "1", "1")
    database.clear_history(db_path)
    assert _query(db_path, "SELECT x FROM keep") == [(1,)]
    assert _query(db_path, "PRAGMA user_version") == [(database.SCHEMA_VERSION,)]
    database.ping(db_path)


def test_clear_is_committed_and_survives_reopen(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1", "1")
    database.clear_history(db_path)
    database.init_db(db_path)
    assert database.get_history(db_path) == []


# --- AC4: persistence across reopen ---------------------------------------


def test_entries_visible_to_independent_connection(db_path):
    database.init_db(db_path)
    entry = database.add_entry(db_path, "√9", "3")
    rows = _query(db_path, "SELECT id, expression, result, created_at FROM history")
    assert rows == [(entry["id"], "√9", "3", entry["created_at"])]


def test_unicode_and_long_values_persist(db_path):
    database.init_db(db_path)
    long_expr = "1+" * 500 + "1"
    e1 = database.add_entry(db_path, "12×3÷4−1", "8")
    e2 = database.add_entry(db_path, long_expr, "501")
    database.init_db(db_path)
    assert database.get_history(db_path) == [e2, e1]


def test_data_survives_after_file_copy(db_path, tmp_path):
    """The file on disk holds everything; a copied file has the same history."""
    database.init_db(db_path)
    entries = [database.add_entry(db_path, str(i), str(i)) for i in range(3)]
    copy_path = str(tmp_path / "copy.db")
    with open(db_path, "rb") as src, open(copy_path, "wb") as dst:
        dst.write(src.read())
    assert database.get_history(copy_path) == list(reversed(entries))


def test_history_isolated_between_database_files(tmp_path):
    a = str(tmp_path / "a.db")
    b = str(tmp_path / "b.db")
    database.init_db(a)
    database.init_db(b)
    database.add_entry(a, "1", "1")
    assert database.get_history(b) == []
    database.clear_history(b)
    assert len(database.get_history(a)) == 1


# --- negative: operations before init --------------------------------------


def test_add_entry_without_table_raises(db_path):
    with pytest.raises(sqlite3.OperationalError):
        database.add_entry(db_path, "1", "1")


def test_not_null_constraint_rejects_none(db_path):
    database.init_db(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        database.add_entry(db_path, None, "1")
    assert database.get_history(db_path) == []


def test_file_removable_after_failed_operation(db_path):
    """Connections are closed even when a query fails (Windows file lock)."""
    database.init_db(db_path)
    with pytest.raises(sqlite3.IntegrityError):
        database.add_entry(db_path, "1", None)
    os.remove(db_path)
    assert not os.path.exists(db_path)
