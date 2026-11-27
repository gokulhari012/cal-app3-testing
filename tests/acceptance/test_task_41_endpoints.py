"""Acceptance tests for task #41 / REQ-003: minimal Flask endpoints (app.py).

The tests exercise:
* the running staging server (APP_BASE_URL) over real HTTP,
* the real ``python app.py`` entry point in a subprocess (restart persistence),
* the real ``create_app()`` factory and ``main()`` runner.
Only the standard library is used for HTTP.
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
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
import database  # noqa: E402

BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")
ENV_NAMES = (
    "CALCULATOR_DB_PATH",
    "CALCULATOR_HOST",
    "CALCULATOR_PORT",
    "CALCULATOR_LOG_LEVEL",
)
HISTORY_KEYS = {"id", "expression", "result", "created_at"}


# --------------------------------------------------------------------------- helpers
def http(method, url, body=None, headers=None, timeout=10):
    """Return (status, headers, text) without raising on HTTP errors."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


def post_json(base, payload, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    status, headers, text = http(
        "POST", base + "/api/calculate", body=body,
        headers={"Content-Type": "application/json"},
    )
    return status, headers, text


def get_history(base):
    status, headers, text = http("GET", base + "/api/history")
    assert status == 200, text
    assert headers.get("Content-Type", "").startswith("application/json")
    return json.loads(text)


def clear_history(base):
    status, headers, text = http("DELETE", base + "/api/history")
    assert status == 200, text
    return headers, json.loads(text)


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def clean_env(**overrides):
    env = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
    env["PYTHONUNBUFFERED"] = "1"
    env.update(overrides)
    return env


class RunningApp:
    """Launch ``python app.py`` and collect its combined output."""

    def __init__(self, env):
        self.lines = []
        self.proc = subprocess.Popen(
            [sys.executable, "app.py"],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        for line in self.proc.stdout:
            self.lines.append(line.rstrip("\n"))

    @property
    def output(self):
        return "\n".join(self.lines)

    def wait_healthy(self, port, timeout=20):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(
                    "app exited early with %s:\n%s" % (self.proc.returncode, self.output)
                )
            try:
                status, _, _ = http("GET", "http://127.0.0.1:%d/health" % port, timeout=2)
                if status == 200:
                    return
            except (urllib.error.URLError, ConnectionError, socket.timeout) as exc:
                last = exc
            time.sleep(0.2)
        raise AssertionError("app never became healthy (%s):\n%s" % (last, self.output))

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        self._reader.join(timeout=5)


@pytest.fixture
def launched():
    apps = []

    def _launch(env):
        running = RunningApp(env)
        apps.append(running)
        return running

    yield _launch
    for running in apps:
        running.stop()


@pytest.fixture
def staging():
    """Start each staging test from an empty history and leave it empty."""
    clear_history(BASE_URL)
    yield BASE_URL
    clear_history(BASE_URL)


def _db_count(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]


# ====================================== Criterion 1: Minimal Flask endpoints
# --- GET / -------------------------------------------------------------------
def test_get_index_serves_calculator_page():
    status, headers, text = http("GET", BASE_URL + "/")
    assert status == 200
    assert "text/html" in headers.get("Content-Type", "")
    assert "<html" in text.lower()
    assert "Student Calculator" in text


# --- POST /api/calculate success ----------------------------------------------
@pytest.mark.parametrize(
    "expression,result",
    [
        ("2+3", "5"),
        ("2+3*4", "14"),
        ("12×3+4", "40"),
        ("8÷2", "4"),
        ("7.5-2.5", "5"),
        ("50%", "0.5"),
        ("0.1+0.2", "0.3"),
        ("-5+3", "-2"),
    ],
)
def test_calculate_success_returns_result_and_saves(staging, expression, result):
    status, headers, text = post_json(staging, {"expression": expression})
    assert status == 200, text
    assert headers.get("Content-Type", "").startswith("application/json")
    assert json.loads(text) == {"expression": expression, "result": result}

    history = get_history(staging)
    assert len(history) == 1
    entry = history[0]
    assert set(entry) == HISTORY_KEYS
    assert entry["expression"] == expression
    assert entry["result"] == result
    assert isinstance(entry["id"], int)
    assert isinstance(entry["created_at"], str) and entry["created_at"]


def test_calculate_trims_expression_before_evaluating_and_saving(staging):
    status, _, text = post_json(staging, {"expression": "  2 + 3  "})
    assert status == 200, text
    body = json.loads(text)
    assert body["result"] == "5"
    assert body["expression"] == "2 + 3"
    assert get_history(staging)[0]["expression"] == "2 + 3"


def test_calculate_response_keeps_unicode_symbols(staging):
    status, _, text = post_json(staging, {"expression": "6×7"})
    assert status == 200
    assert json.loads(text)["expression"] == "6×7"
    assert get_history(staging)[0]["expression"] == "6×7"


# --- GET /api/history -----------------------------------------------------------
def test_history_empty_list_when_nothing_saved(staging):
    assert get_history(staging) == []


def test_history_newest_first(staging):
    for expr in ("1+1", "2+2", "3+3"):
        assert post_json(staging, {"expression": expr})[0] == 200
    history = get_history(staging)
    assert [h["expression"] for h in history] == ["3+3", "2+2", "1+1"]
    assert [h["result"] for h in history] == ["6", "4", "2"]
    ids = [h["id"] for h in history]
    assert ids == sorted(ids, reverse=True)


def test_history_limited_to_50_items(staging):
    for i in range(53):
        assert post_json(staging, {"expression": "%d+0" % i})[0] == 200
    history = get_history(staging)
    assert len(history) == 50
    assert history[0]["expression"] == "52+0"
    assert history[-1]["expression"] == "3+0"


# --- DELETE /api/history --------------------------------------------------------
def test_delete_history_clears_all_entries(staging):
    for expr in ("4*4", "9-1"):
        assert post_json(staging, {"expression": expr})[0] == 200
    assert len(get_history(staging)) == 2

    headers, body = clear_history(staging)
    assert headers.get("Content-Type", "").startswith("application/json")
    assert body == {"success": True}
    assert get_history(staging) == []

    # The store still works after a clear: new entries show up again.
    assert post_json(staging, {"expression": "1+2"})[0] == 200
    assert [h["result"] for h in get_history(staging)] == ["3"]


def test_unsupported_methods_return_json_405():
    status, headers, text = http("GET", BASE_URL + "/api/calculate")
    assert status == 405
    assert headers.get("Content-Type", "").startswith("application/json")
    assert "error" in json.loads(text)
    status, _, text = http("PUT", BASE_URL + "/api/history", body=b"{}",
                           headers={"Content-Type": "application/json"})
    assert status == 405
    assert "error" in json.loads(text)


# --- Factory, defaults and runner ------------------------------------------------
def test_create_app_factory_accepts_config_and_initialises_db(tmp_path):
    db = tmp_path / "factory.db"
    assert not db.exists()
    application = app_module.create_app({"TESTING": True, "DATABASE": str(db)})
    assert application.config["DATABASE"] == str(db)
    assert db.is_file(), "database must be initialised on startup"
    with closing(sqlite3.connect(str(db))) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(history)")}
    assert HISTORY_KEYS <= cols

    client = application.test_client()
    assert client.get("/").status_code == 200
    resp = client.post("/api/calculate", json={"expression": "2+3"})
    assert resp.status_code == 200
    assert resp.get_json() == {"expression": "2+3", "result": "5"}
    assert _db_count(str(db)) == 1


def test_create_app_default_database_is_calculator_db_next_to_app_py(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    initialised = []
    # Do not touch the developer's real calculator.db: record the path instead.
    monkeypatch.setattr(database, "init_db", lambda path: initialised.append(path))
    application = app_module.create_app()
    expected = os.path.join(os.path.dirname(os.path.abspath(app_module.__file__)),
                            "calculator.db")
    assert os.path.normcase(application.config["DATABASE"]) == os.path.normcase(expected)
    assert [os.path.normcase(p) for p in initialised] == [os.path.normcase(expected)]


def test_main_runs_on_127_0_0_1_port_5000_with_debug_off(monkeypatch, tmp_path):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(database, "init_db", lambda path: None)
    calls = []

    def fake_run(self, *args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(app_module.Flask, "run", fake_run)
    app_module.main()
    assert len(calls) == 1
    args, kwargs = calls[0]
    params = dict(zip(("host", "port", "debug"), args))
    params.update(kwargs)
    assert params.get("host") == "127.0.0.1"
    assert params.get("port") == 5000
    assert params.get("debug") is False


def test_app_py_has_main_guard():
    with open(os.path.join(PROJECT_ROOT, "app.py"), encoding="utf-8") as fh:
        source = fh.read()
    assert "if __name__ == \"__main__\":" in source or "if __name__ == '__main__':" in source
    assert "debug=True" not in source


def test_python_app_py_serves_endpoints_and_history_survives_restart(tmp_path, launched):
    db = tmp_path / "restart.db"
    port = free_port()
    env = clean_env(CALCULATOR_PORT=str(port), CALCULATOR_DB_PATH=str(db))
    base = "http://127.0.0.1:%d" % port

    first = launched(env)
    first.wait_healthy(port)
    status, _, html = http("GET", base + "/")
    assert status == 200 and "text/html" in http("GET", base + "/")[1].get("Content-Type", "")
    assert post_json(base, {"expression": "10÷4"})[0] == 200
    assert post_json(base, {"expression": "3×3"})[0] == 200
    assert post_json(base, {"expression": "8÷0"})[0] == 400
    before = get_history(base)
    assert [(h["expression"], h["result"]) for h in before] == [("3×3", "9"), ("10÷4", "2.5")]
    first.stop()
    assert "Debugger is active" not in first.output
    assert "Debug mode: on" not in first.output
    assert "Traceback" not in first.output

    second = launched(env)
    second.wait_healthy(port)
    after = get_history(base)
    assert after == before, "history must survive a server restart"
    _, body = clear_history(base)
    assert body == {"success": True}
    assert get_history(base) == []
    second.stop()
    assert _db_count(str(db)) == 0
