"""Tests for database.py (schema migration and history helpers)."""
from __future__ import annotations

import ast
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

import database


def _query(db_path, sql, params=()):
    with closing(sqlite3.connect(db_path)) as conn:
        return conn.execute(sql, params).fetchall()


def _user_version(db_path):
    return _query(db_path, "PRAGMA user_version")[0][0]


def test_schema_version_matches_last_migration():
    assert database.SCHEMA_VERSION == 1
    assert database.MIGRATIONS[-1][0] == database.SCHEMA_VERSION


def test_each_migration_records_its_own_version_with_a_literal():
    versions = [m[0] for m in database.MIGRATIONS]
    assert versions == sorted(set(versions))
    for version, _sql, version_sql in database.MIGRATIONS:
        assert version_sql == "PRAGMA user_version = {}".format(version)


def _is_built_string(node):
    """True if an AST node builds a string at runtime (format/concat/f-string/%)."""
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    ):
        return True
    return False


def test_database_module_never_passes_built_sql_to_execute():
    """Regression for issue 11: no execute() call may receive SQL built from
    string formatting or concatenation."""
    with open(database.__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    offenders = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"execute", "executemany", "executescript"}
            and node.args
            and _is_built_string(node.args[0])
        ):
            offenders.append(node.lineno)
    assert offenders == []


def test_init_db_creates_file_table_and_version(db_path):
    database.init_db(db_path)
    assert os.path.isfile(db_path)
    tables = _query(
        db_path, "SELECT name FROM sqlite_master WHERE type='table' AND name='history'"
    )
    assert tables == [("history",)]
    columns = [row[1] for row in _query(db_path, "PRAGMA table_info(history)")]
    assert columns == ["id", "expression", "result", "created_at"]
    assert _user_version(db_path) == database.SCHEMA_VERSION


def test_init_db_is_idempotent_and_keeps_rows(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "2+3", "5")
    database.init_db(db_path)
    assert _user_version(db_path) == 1
    history = database.get_history(db_path)
    assert len(history) == 1
    assert history[0]["expression"] == "2+3"


def test_init_db_upgrades_unversioned_database(db_path):
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                "CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " expression TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO history (expression, result, created_at) VALUES (?, ?, ?)",
                ("1+1", "2", "2026-01-01T00:00:00+00:00"),
            )
    assert _user_version(db_path) == 0

    database.init_db(db_path)

    assert _user_version(db_path) == 1
    rows = database.get_history(db_path)
    assert [(r["expression"], r["result"]) for r in rows] == [("1+1", "2")]


def test_init_db_creates_missing_parent_directory(tmp_path):
    path = str(tmp_path / "nested" / "dir" / "calc.db")
    database.init_db(path)
    assert os.path.isfile(path)


def test_add_entry_returns_saved_row(db_path):
    database.init_db(db_path)
    entry = database.add_entry(db_path, "12×3+4", "40")
    assert set(entry) == {"id", "expression", "result", "created_at"}
    assert isinstance(entry["id"], int)
    assert entry["expression"] == "12×3+4"
    assert entry["result"] == "40"
    created = datetime.fromisoformat(entry["created_at"])
    assert created.utcoffset() == timedelta(0)
    assert database.get_history(db_path) == [entry]


def test_get_history_newest_first_and_limit(db_path):
    database.init_db(db_path)
    for i in range(55):
        database.add_entry(db_path, "{}+0".format(i), str(i))
    history = database.get_history(db_path)
    assert len(history) == 50
    assert history[0]["result"] == "54"
    assert history[-1]["result"] == "5"
    assert len(database.get_history(db_path, limit=3)) == 3


def test_clear_history_empties_table(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1+1", "2")
    database.clear_history(db_path)
    assert database.get_history(db_path) == []


def test_sql_injection_is_stored_literally(db_path):
    database.init_db(db_path)
    nasty = "1'); DROP TABLE history; --"
    database.add_entry(db_path, nasty, "x")
    assert database.get_history(db_path)[0]["expression"] == nasty


def test_ping_succeeds_on_valid_db(db_path):
    database.init_db(db_path)
    database.ping(db_path)


def test_ping_raises_when_directory_missing(tmp_path):
    with pytest.raises(sqlite3.Error):
        database.ping(str(tmp_path / "missing" / "x.db"))
