"""Supplementary tests for Task #41 (REQ-003 / PRD FR3): runner defaults,
default DB location, storage consistency and error-path regressions."""
from __future__ import annotations

import os
import sqlite3

import flask
import pytest

import app as app_module
import config as app_config
import database

INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _calc(client, expression):
    return client.post("/api/calculate", json={"expression": expression})


def _row_count(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    finally:
        conn.close()


# --- runner / factory defaults -----------------------------------------------

def test_main_defaults_to_localhost_5000_debug_off(monkeypatch, tmp_path, restore_root_logger):
    captured = {}
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: captured.update(kw))
    # Keep the real project database untouched; host/port use their defaults.
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "run.db"))
    app_module.main()
    assert captured == {"host": "127.0.0.1", "port": 5000, "debug": False}


def test_app_py_has_main_guard():
    with open(os.path.join(PROJECT_ROOT, "app.py"), encoding="utf-8") as fh:
        source = fh.read()
    assert 'if __name__ == "__main__":' in source or "if __name__ == '__main__':" in source


def test_default_database_is_calculator_db_next_to_app_py():
    expected = os.path.join(PROJECT_ROOT, "calculator.db")
    assert os.path.normcase(os.path.abspath(app_config.DEFAULT_DB_PATH)) == os.path.normcase(expected)


def test_create_app_without_config_uses_default_db(monkeypatch):
    seen = []
    monkeypatch.setattr(database, "init_db", lambda path: seen.append(path))
    application = app_module.create_app()
    assert application.config["DATABASE"] == app_config.DEFAULT_DB_PATH
    assert seen == [app_config.DEFAULT_DB_PATH]
    assert application.debug is False


def test_database_initialised_on_startup(db_path):
    assert not os.path.exists(db_path)
    app_module.create_app({"TESTING": True, "DATABASE": db_path})
    assert os.path.isfile(db_path)
    assert _row_count(db_path) == 0


# --- POST /api/calculate success details --------------------------------------

def test_division_symbol_kept_and_result_is_string(client):
    response = _calc(client, "9÷3")
    assert response.status_code == 200
    body = response.get_json()
    assert body == {"expression": "9÷3", "result": "3"}
    assert isinstance(body["result"], str)
    assert response.is_json


def test_trimmed_expression_is_what_is_stored(client, db_path):
    assert _calc(client, "  12×3+4\t").status_code == 200
    items = client.get("/api/history").get_json()
    assert items[0]["expression"] == "12×3+4"
    assert items[0]["result"] == "40"
    assert _row_count(db_path) == 1


def test_success_returns_200_not_201(client):
    assert _calc(client, "1+1").status_code == 200


# --- errors: 400 JSON and nothing saved (checked at the DB level) --------------

@pytest.mark.parametrize(
    "expression, message",
    [
        ("8/0", DIV_ZERO),
        ("  8÷0  ", DIV_ZERO),
        ("5+1/0", DIV_ZERO),
        ("5+", INVALID),
        ("2**3", INVALID),
        ("__import__('os')", INVALID),
        ("1;DROP TABLE history", INVALID),
    ],
)
def test_error_returns_400_json_and_db_unchanged(client, db_path, expression, message):
    assert _calc(client, "1+1").status_code == 200
    before = _row_count(db_path)
    response = _calc(client, expression)
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json() == {"error": message}
    assert _row_count(db_path) == before == 1


def test_error_after_success_does_not_alter_history(client):
    _calc(client, "2+3")
    before = client.get("/api/history").get_json()
    _calc(client, "8/0")
    _calc(client, "abc")
    assert client.get("/api/history").get_json() == before


# --- history ------------------------------------------------------------------

def test_history_is_json_list(client):
    response = client.get("/api/history")
    assert response.status_code == 200
    assert response.is_json
    assert isinstance(response.get_json(), list)


def test_delete_then_calculate_again(client, db_path):
    _calc(client, "1+1")
    assert client.delete("/api/history").get_json() == {"success": True}
    assert _row_count(db_path) == 0
    assert _calc(client, "3*3").status_code == 200
    items = client.get("/api/history").get_json()
    assert [(i["expression"], i["result"]) for i in items] == [("3*3", "9")]


def test_delete_is_idempotent(client):
    for _ in range(2):
        response = client.delete("/api/history")
        assert response.status_code == 200
        assert response.get_json() == {"success": True}


def test_history_db_failure_returns_generic_500(client, monkeypatch):
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("boom /private/x")

    monkeypatch.setattr(database, "get_history", broken)
    response = client.get("/api/history")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error"}
    assert "private" not in response.get_data(as_text=True)


def test_clear_db_failure_returns_generic_500(client, monkeypatch):
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(database, "clear_history", broken)
    response = client.delete("/api/history")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error"}


def test_put_on_history_is_405_json(client):
    response = client.put("/api/history")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}
