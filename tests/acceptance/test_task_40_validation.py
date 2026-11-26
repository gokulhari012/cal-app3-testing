"""Independent validation for task #40 / REQ-002 (SQLite history in database.py).

Complements test_task_40_history.py with extra edge cases: pre-existing files,
ordering by id (not timestamp), a real separate-process reopen, and the running
staging server's health endpoint.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import textwrap
from contextlib import closing

import pytest

import app as app_module
import config
import database

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _tables(path):
    with closing(sqlite3.connect(path)) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


# --- AC1 ---------------------------------------------------------------------


def test_ac1_table_created_in_existing_empty_file(tmp_path):
    path = str(tmp_path / "empty.db")
    open(path, "wb").close()
    database.init_db(path)
    assert "history" in _tables(path)


def test_ac1_table_created_alongside_unrelated_tables(tmp_path):
    path = str(tmp_path / "other.db")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE notes (x TEXT)")
        conn.execute("INSERT INTO notes VALUES ('keep')")
        conn.commit()
    database.init_db(path)
    assert {"history", "notes"} <= _tables(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT x FROM notes").fetchall() == [("keep",)]


def test_ac1_table_created_in_missing_subdirectory_on_app_startup(tmp_path):
    path = str(tmp_path / "nested" / "dir" / "calc.db")
    application = app_module.create_app({"TESTING": True, "DATABASE": path})
    assert os.path.exists(path)
    assert "history" in _tables(path)
    resp = application.test_client().get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "database": "ok"}


def test_ac1_default_database_is_calculator_db():
    assert os.path.basename(config.DEFAULT_DB_PATH) == "calculator.db"
    assert config.load_config({})["DATABASE"] == config.DEFAULT_DB_PATH


# --- AC2 ---------------------------------------------------------------------


def test_ac2_order_is_by_id_not_timestamp(db_path):
    database.init_db(db_path)
    # Rows inserted with identical / reversed timestamps: order must follow id.
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executemany(
            "INSERT INTO history (expression, result, created_at) VALUES (?, ?, ?)",
            [("a", "1", "2030-01-01T00:00:00+00:00"),
             ("b", "2", "2020-01-01T00:00:00+00:00"),
             ("c", "3", "2025-01-01T00:00:00+00:00")],
        )
        conn.commit()
    assert [r["expression"] for r in database.get_history(db_path)] == ["c", "b", "a"]


def test_ac2_exactly_50_and_fewer_than_50(db_path):
    database.init_db(db_path)
    for i in range(10):
        database.add_entry(db_path, str(i), str(i))
    assert len(database.get_history(db_path)) == 10
    for i in range(10, 50):
        database.add_entry(db_path, str(i), str(i))
    rows = database.get_history(db_path)
    assert len(rows) == 50
    assert rows[0]["expression"] == "49" and rows[-1]["expression"] == "0"
    database.add_entry(db_path, "50", "50")
    rows = database.get_history(db_path)
    assert len(rows) == 50
    assert rows[0]["expression"] == "50" and rows[-1]["expression"] == "1"


def test_ac2_default_limit_is_50():
    import inspect

    assert inspect.signature(database.get_history).parameters["limit"].default == 50


# --- AC3 ---------------------------------------------------------------------


def test_ac3_clear_on_empty_table_and_repeat(db_path):
    database.init_db(db_path)
    database.clear_history(db_path)
    assert database.get_history(db_path) == []
    for i in range(60):
        database.add_entry(db_path, str(i), str(i))
    database.clear_history(db_path)
    database.clear_history(db_path)
    assert database.get_history(db_path) == []
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0


def test_ac3_clear_persists_after_reopen(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "1+1", "2")
    database.clear_history(db_path)
    database.init_db(db_path)
    assert database.get_history(db_path) == []


# --- AC4 ---------------------------------------------------------------------


def test_ac4_data_survives_separate_process(db_path):
    database.init_db(db_path)
    database.add_entry(db_path, "2^3", "8")
    database.add_entry(db_path, "10/4", "2.5")
    script = textwrap.dedent(
        """
        import json, sys
        sys.path.insert(0, sys.argv[1])
        import database
        database.init_db(sys.argv[2])
        print(json.dumps([[r["expression"], r["result"]] for r in database.get_history(sys.argv[2])]))
        """
    )
    out = subprocess.run(
        [sys.executable, "-c", script, PROJECT_ROOT, db_path],
        capture_output=True, text=True, timeout=60, check=True,
    ).stdout.strip()
    assert out == '[["10/4", "2.5"], ["2^3", "8"]]'


def test_ac4_unicode_and_long_values_round_trip(db_path):
    database.init_db(db_path)
    expr = "√(16) × 2 − 1 " + "1+" * 500 + "1"
    entry = database.add_entry(db_path, expr, "501")
    database.init_db(db_path)
    assert database.get_history(db_path) == [entry]


# --- Staging integration -----------------------------------------------------


def test_staging_health_reports_database_ok():
    base = os.environ.get("APP_BASE_URL")
    if not base:
        pytest.skip("APP_BASE_URL not set")
    import urllib.request
    import json

    with urllib.request.urlopen(base.rstrip("/") + "/health", timeout=10) as resp:
        assert resp.status == 200
        assert json.loads(resp.read()) == {"status": "ok", "database": "ok"}
