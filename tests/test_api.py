"""Tests for the JSON API endpoints (Task #41, REQ-003 / PRD FR3)."""
from __future__ import annotations

import json
import sqlite3

import pytest

import app as app_module
import database

INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"


def _calc(client, expression):
    return client.post("/api/calculate", json={"expression": expression})


def _history(client):
    response = client.get("/api/history")
    assert response.status_code == 200
    return response.get_json()


# --- GET / -------------------------------------------------------------------

def test_index_returns_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"


# --- POST /api/calculate: success ---------------------------------------------

@pytest.mark.parametrize(
    "expression, expected_expression, expected_result",
    [
        ("2+3", "2+3", "5"),
        ("12×3+4", "12×3+4", "40"),
        (" 2+2 ", "2+2", "4"),
        ("0.1+0.2", "0.1+0.2", "0.3"),
        ("50%", "50%", "0.5"),
    ],
)
def test_calculate_success(client, expression, expected_expression, expected_result):
    response = _calc(client, expression)
    assert response.status_code == 200
    assert response.get_json() == {
        "expression": expected_expression,
        "result": expected_result,
    }


def test_calculate_keeps_unicode_operator_in_raw_body(client):
    response = _calc(client, "12×3+4")
    assert "×" in response.get_data(as_text=True)


def test_calculate_saves_entry(client):
    _calc(client, "2+3")
    items = _history(client)
    assert len(items) == 1
    item = items[0]
    assert set(item) == {"id", "expression", "result", "created_at"}
    assert item["expression"] == "2+3"
    assert item["result"] == "5"


# --- POST /api/calculate: errors ----------------------------------------------

@pytest.mark.parametrize(
    "expression, message",
    [
        ("8/0", DIV_ZERO),
        ("8÷0", DIV_ZERO),
        ("5+", INVALID),
        ("", INVALID),
        ("   ", INVALID),
        ("abc", INVALID),
        ("1" * 101, INVALID),
    ],
)
def test_calculate_errors_return_400_json(client, expression, message):
    response = _calc(client, expression)
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json() == {"error": message}
    assert _history(client) == []


BAD_BODIES = [
    {"json": {}},
    {"json": {"expression": 5}},
    {"json": {"expression": None}},
    {"json": {"expression": True}},
    {"json": {"expression": ["1"]}},
    {"json": {"expr": "1+1"}},
    {"json": ["1+1"]},
    {"json": "1+1"},
    {"data": "1+1", "content_type": "text/plain"},
    {"data": "{not json", "content_type": "application/json"},
    {"data": b""},
    {"data": b"", "content_type": "application/json"},
]


@pytest.mark.parametrize("kwargs", BAD_BODIES)
def test_calculate_bad_bodies_return_invalid(client, kwargs):
    response = client.post("/api/calculate", **kwargs)
    assert response.status_code == 400
    assert response.get_json() == {"error": INVALID}


def test_errors_never_save(client, monkeypatch):
    calls = []
    real_add = database.add_entry

    def spy(*args, **kwargs):
        calls.append(args)
        return real_add(*args, **kwargs)

    monkeypatch.setattr(database, "add_entry", spy)

    for expression in ("8/0", "8÷0", "5+", "", "abc", "1" * 101):
        assert _calc(client, expression).status_code == 400
    for kwargs in BAD_BODIES:
        assert client.post("/api/calculate", **kwargs).status_code == 400

    assert calls == []
    assert _history(client) == []

    # A valid request afterwards does go through the spy.
    assert _calc(client, "1+1").status_code == 200
    assert len(calls) == 1


# --- GET /api/history ---------------------------------------------------------

def test_history_empty(client):
    assert _history(client) == []


def test_history_newest_first(client):
    for expression in ("1+1", "2+2", "3+3"):
        assert _calc(client, expression).status_code == 200
    items = _history(client)
    assert [item["result"] for item in items] == ["6", "4", "2"]
    ids = [item["id"] for item in items]
    assert all(a > b for a, b in zip(ids, ids[1:]))


def test_history_limited_to_50(app, client):
    for i in range(55):
        database.add_entry(app.config["DATABASE"], "{}+0".format(i), str(i))
    items = _history(client)
    assert len(items) == 50
    assert items[0]["result"] == "54"


# --- DELETE /api/history ------------------------------------------------------

def test_delete_history(client):
    _calc(client, "1+1")
    _calc(client, "2+2")
    response = client.delete("/api/history")
    assert response.status_code == 200
    assert response.get_json() == {"success": True}
    assert _history(client) == []


def test_delete_empty_history(client):
    response = client.delete("/api/history")
    assert response.status_code == 200
    assert response.get_json() == {"success": True}


# --- persistence --------------------------------------------------------------

def test_history_persists_across_app_instances(db_path):
    app_a = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    assert _calc(app_a.test_client(), "7*6").status_code == 200

    app_b = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    items = _history(app_b.test_client())
    assert [(i["expression"], i["result"]) for i in items] == [("7*6", "42")]


# --- methods, size limit, failures --------------------------------------------

def test_get_on_calculate_is_405_json(client):
    response = client.get("/api/calculate")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}


def test_post_on_history_is_405_json(client):
    response = client.post("/api/history", json={})
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}


def test_oversized_calculate_body_is_413_json(client):
    body = json.dumps({"expression": "1" * (17 * 1024)})
    response = client.post("/api/calculate", data=body, content_type="application/json")
    assert response.status_code == 413
    assert response.get_json() == {"error": "Request Entity Too Large"}
    assert _history(client) == []


def test_database_failure_returns_generic_500(client, monkeypatch):
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error at /secret/path")

    monkeypatch.setattr(database, "add_entry", broken)
    response = _calc(client, "1+1")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error"}
    body = response.get_data(as_text=True)
    assert "secret" not in body
    assert "OperationalError" not in body


# --- factory ------------------------------------------------------------------

def test_create_app_accepts_config_keyword(db_path):
    application = app_module.create_app(config={"TESTING": True, "DATABASE": db_path})
    assert application.config["DATABASE"] == db_path
    assert application.debug is False
    assert _calc(application.test_client(), "2*3").get_json()["result"] == "6"


def test_create_app_accepts_config_positionally(db_path):
    application = app_module.create_app({"TESTING": True, "DATABASE": db_path})
    assert application.config["DATABASE"] == db_path
    assert application.debug is False


def test_api_routes_registered(app):
    rules = {}
    for rule in app.url_map.iter_rules():
        rules.setdefault(rule.rule, set()).update(rule.methods)
    assert "POST" in rules["/api/calculate"]
    assert {"GET", "DELETE"} <= rules["/api/history"]
