"""Acceptance tests for task #41, criterion 2:
Errors return 400 JSON {'error': msg}, and nothing is saved.

Exercised against the running staging server (APP_BASE_URL) over real HTTP,
and against a fresh create_app() instance whose SQLite file is inspected
directly to prove nothing was written.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from contextlib import closing

import pytest

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import app as app_module  # noqa: E402

BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")
INVALID = "Invalid expression"
DIV0 = "Cannot divide by zero"


def http(method, url, body=None, headers=None, timeout=10):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


def post_raw(base, body, content_type="application/json"):
    headers = {"Content-Type": content_type} if content_type else {}
    return http("POST", base + "/api/calculate", body=body, headers=headers)


def history(base):
    status, _, text = http("GET", base + "/api/history")
    assert status == 200, text
    return json.loads(text)


@pytest.fixture
def staging():
    status, _, _ = http("DELETE", BASE_URL + "/api/history")
    assert status == 200
    yield BASE_URL
    http("DELETE", BASE_URL + "/api/history")


def assert_json_error(status, headers, text, message):
    assert status == 400, (status, text)
    assert headers.get("Content-Type", "").startswith("application/json"), headers
    assert json.loads(text) == {"error": message}


EXPRESSION_ERRORS = [
    ("8÷0", DIV0),
    ("8/0", DIV0),
    ("5+10/0", DIV0),
    ("1/(0)", INVALID),
    ("", INVALID),
    ("   ", INVALID),
    ("5+", INVALID),
    ("5*/2", INVALID),
    ("1.2.3", INVALID),
    ("2^3", INVALID),
    ("abc", INVALID),
    ("__import__('os')", INVALID),
    ("1" * 101, INVALID),
]


@pytest.mark.parametrize("expression,message", EXPRESSION_ERRORS)
def test_invalid_expression_returns_400_json_error_and_saves_nothing(
    staging, expression, message
):
    # Seed one valid entry so we can prove the error leaves history unchanged.
    status, _, text = post_raw(staging, json.dumps({"expression": "1+1"}).encode())
    assert status == 200, text
    before = history(staging)
    assert len(before) == 1

    status, headers, text = post_raw(
        staging, json.dumps({"expression": expression}).encode("utf-8")
    )
    assert_json_error(status, headers, text, message)
    assert history(staging) == before


BAD_BODIES = [
    ("missing expression", b"{}"),
    ("null expression", b'{"expression": null}'),
    ("numeric expression", b'{"expression": 5}'),
    ("list expression", b'{"expression": ["2+3"]}'),
    ("object expression", b'{"expression": {"a": 1}}'),
    ("bool expression", b'{"expression": true}'),
    ("json array body", b'["2+3"]'),
    ("json string body", b'"2+3"'),
    ("malformed json", b'{"expression": "2+3"'),
    ("empty body", b""),
]


@pytest.mark.parametrize("label,body", BAD_BODIES, ids=[b[0] for b in BAD_BODIES])
def test_bad_request_body_returns_400_invalid_expression_and_saves_nothing(
    staging, label, body
):
    status, headers, text = post_raw(staging, body)
    assert_json_error(status, headers, text, INVALID)
    assert history(staging) == []


def test_non_json_content_type_returns_400_and_saves_nothing(staging):
    status, headers, text = post_raw(
        staging, b"expression=2%2B3", content_type="application/x-www-form-urlencoded"
    )
    assert_json_error(status, headers, text, INVALID)
    assert history(staging) == []


def test_workflow_mixed_success_and_errors_only_successes_saved(staging):
    """User workflow: calculate, hit errors, calculate again; history shows only successes."""
    steps = [
        ("2+3", 200),
        ("8÷0", 400),
        ("5+", 400),
        ("4×4", 200),
        ("", 400),
    ]
    for expression, expected in steps:
        status, _, text = post_raw(staging, json.dumps({"expression": expression}).encode())
        assert status == expected, (expression, text)
    items = history(staging)
    assert [(h["expression"], h["result"]) for h in items] == [("4×4", "16"), ("2+3", "5")]


def test_errors_write_nothing_to_sqlite_file_and_survive_restart(tmp_path):
    db = str(tmp_path / "errors.db")
    application = app_module.create_app({"TESTING": True, "DATABASE": db})
    client = application.test_client()

    for expression, message in [("8/0", DIV0), ("5+", INVALID), ("x", INVALID)]:
        resp = client.post("/api/calculate", json={"expression": expression})
        assert resp.status_code == 400
        assert resp.is_json
        assert resp.get_json() == {"error": message}
    resp = client.post("/api/calculate", json={"expression": 7})
    assert resp.status_code == 400 and resp.get_json() == {"error": INVALID}

    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0

    # A new app instance on the same DB (restart) still sees no saved entries.
    restarted = app_module.create_app({"TESTING": True, "DATABASE": db}).test_client()
    assert restarted.get("/api/history").get_json() == []


def test_error_response_is_not_html_and_leaks_no_traceback(staging):
    status, headers, text = post_raw(staging, b"{not json")
    assert status == 400
    assert "<html" not in text.lower()
    assert "Traceback" not in text
    assert set(json.loads(text)) == {"error"}
