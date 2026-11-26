"""Acceptance tests for task #38: project skeleton.

These tests exercise the real application: the running staging server
(APP_BASE_URL), the real ``python app.py`` entry point in a subprocess, and
the real ``create_app()`` factory. Only the standard library is used for HTTP.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")
ENV_NAMES = (
    "CALCULATOR_DB_PATH",
    "CALCULATOR_HOST",
    "CALCULATOR_PORT",
    "CALCULATOR_LOG_LEVEL",
)
LOG_LINE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} [A-Z]+ [\w.]+: .+")


# --------------------------------------------------------------------------- helpers
def http(method, url, body=None, headers=None, timeout=10):
    """Return (status, headers, text) without raising on HTTP errors."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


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
                status, _, text = http("GET", "http://127.0.0.1:%d/health" % port, timeout=2)
                return status, text
            except (urllib.error.URLError, ConnectionError, socket.timeout) as exc:
                last = exc
                time.sleep(0.2)
        raise AssertionError("app never became reachable (%s):\n%s" % (last, self.output))

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        self._reader.join(timeout=5)


def run_app_to_exit(env, timeout=30):
    return subprocess.run(
        [sys.executable, "app.py"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def read(name):
    with open(os.path.join(PROJECT_ROOT, name), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def launched():
    apps = []

    def _launch(env):
        app = RunningApp(env)
        apps.append(app)
        return app

    yield _launch
    for app in apps:
        app.stop()


@pytest.fixture
def factory():
    sys.path.insert(0, PROJECT_ROOT)
    import app as app_module  # noqa: WPS433

    return app_module


# ===================================================== 1. app starts without errors
def test_staging_health_is_ok():
    status, headers, text = http("GET", BASE_URL + "/health")
    assert status == 200
    assert headers.get("Content-Type", "").startswith("application/json")
    assert json.loads(text) == {"status": "ok", "database": "ok"}


def test_staging_home_page_serves_html_and_assets():
    status, headers, text = http("GET", BASE_URL + "/")
    assert status == 200
    assert "text/html" in headers.get("Content-Type", "")
    assert "Student Calculator" in text
    for asset in ("/static/style.css", "/static/script.js"):
        a_status, _, _ = http("GET", BASE_URL + asset)
        assert a_status == 200, asset


def test_python_app_py_starts_serves_and_logs_cleanly(tmp_path, launched):
    port = free_port()
    db = tmp_path / "nested" / "dir" / "calc.db"
    app = launched(clean_env(CALCULATOR_PORT=str(port), CALCULATOR_DB_PATH=str(db)))
    status, text = app.wait_healthy(port)
    assert status == 200
    assert json.loads(text) == {"status": "ok", "database": "ok"}
    status, _, html = http("GET", "http://127.0.0.1:%d/" % port)
    assert status == 200 and "Student Calculator" in html
    assert db.is_file(), "database file (and missing parent dirs) should be created"
    time.sleep(0.3)
    out = app.output
    assert "Traceback" not in out
    assert " ERROR " not in out and " CRITICAL " not in out
    assert "Starting Student Calculator on http://127.0.0.1:%d/" % port in out
    # Debug mode must be off.
    assert "Debug mode: on" not in out and "Debugger is active" not in out


def test_database_schema_migrated_and_data_persists_across_restart(tmp_path, factory):
    db = str(tmp_path / "persist.db")
    factory.create_app({"TESTING": True, "DATABASE": db})
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] >= 1
        cols = {r[1] for r in conn.execute("PRAGMA table_info(history)")}
    assert {"id", "expression", "result", "created_at"} <= cols

    import database

    database.add_entry(db, "2+3", "5")
    # "Restart": a fresh app on the same file must keep the data (additive migrations).
    app2 = factory.create_app({"TESTING": True, "DATABASE": db})
    assert app2.test_client().get("/health").status_code == 200
    history = database.get_history(db)
    assert [(h["expression"], h["result"]) for h in history] == [("2+3", "5")]


# ============================================ 2. configuration from environment vars
def test_env_example_documents_every_config_variable_without_secrets():
    text = read(".env.example")
    keys = re.findall(r"^\s*([A-Z_][A-Z0-9_]*)\s*=", text, flags=re.M)
    assert set(ENV_NAMES) <= set(keys)
    import config

    for attr in ("ENV_DB_PATH", "ENV_HOST", "ENV_PORT", "ENV_LOG_LEVEL"):
        assert getattr(config, attr) in keys, attr
    # every documented variable has an explanatory comment
    for name in ENV_NAMES:
        idx = text.index(name + "=")
        assert text[:idx].rstrip().splitlines()[-1].lstrip().startswith("#"), name
    assert not re.search(r"(?i)(secret|password|token|api_key)\s*=", text)
    gitignore = read(".gitignore")
    assert re.search(r"^\.env\s*$", gitignore, flags=re.M)


def test_port_and_db_path_env_vars_are_honoured(tmp_path, launched):
    port = free_port()
    db = tmp_path / "custom.db"
    app = launched(clean_env(CALCULATOR_PORT=str(port), CALCULATOR_DB_PATH=str(db),
                             CALCULATOR_HOST="127.0.0.1"))
    status, _ = app.wait_healthy(port)
    assert status == 200
    assert db.is_file()
    assert str(db) in app.output


def test_log_level_env_var_enables_debug_output(tmp_path, launched):
    port = free_port()
    app = launched(clean_env(CALCULATOR_PORT=str(port),
                             CALCULATOR_DB_PATH=str(tmp_path / "d.db"),
                             CALCULATOR_LOG_LEVEL="debug"))
    app.wait_healthy(port)
    time.sleep(0.3)
    assert re.search(r" DEBUG [\w.]+: ", app.output), app.output


def test_log_level_warning_suppresses_info(tmp_path, launched):
    port = free_port()
    app = launched(clean_env(CALCULATOR_PORT=str(port),
                             CALCULATOR_DB_PATH=str(tmp_path / "w.db"),
                             CALCULATOR_LOG_LEVEL="WARNING"))
    app.wait_healthy(port)
    time.sleep(0.3)
    assert " INFO app" not in app.output and " INFO database" not in app.output


@pytest.mark.parametrize(
    "name,value",
    [
        ("CALCULATOR_PORT", "abc"),
        ("CALCULATOR_PORT", "70000"),
        ("CALCULATOR_PORT", "0"),
        ("CALCULATOR_LOG_LEVEL", "LOUD"),
    ],
)
def test_invalid_config_fails_fast_with_exit_code_2(tmp_path, name, value):
    env = clean_env(CALCULATOR_DB_PATH=str(tmp_path / "x.db"), **{name: value})
    result = run_app_to_exit(env)
    assert result.returncode == 2
    assert "Configuration error" in result.stderr
    assert name in result.stderr
    assert "Traceback" not in result.stderr


def test_blank_env_values_fall_back_to_defaults():
    import config

    cfg = config.load_config({n: "  " for n in ENV_NAMES})
    assert cfg["HOST"] == "127.0.0.1"
    assert cfg["PORT"] == 5000
    assert cfg["LOG_LEVEL"] == "INFO"
    assert cfg["DATABASE"] == os.path.join(PROJECT_ROOT, "calculator.db")


def test_create_app_reads_environment(tmp_path, monkeypatch, factory):
    db = str(tmp_path / "fromenv.db")
    monkeypatch.setenv("CALCULATOR_DB_PATH", db)
    monkeypatch.setenv("CALCULATOR_LOG_LEVEL", "ERROR")
    app = factory.create_app()
    assert app.config["DATABASE"] == db
    assert app.config["LOG_LEVEL"] == "ERROR"
    assert os.path.isfile(db)


# ============================================== 3. logging and error handling
def test_log_lines_use_documented_format(tmp_path, launched):
    port = free_port()
    app = launched(clean_env(CALCULATOR_PORT=str(port),
                             CALCULATOR_DB_PATH=str(tmp_path / "f.db")))
    app.wait_healthy(port)
    time.sleep(0.3)
    ours = [l for l in app.lines if " INFO app" in l or " INFO database" in l
            or " INFO __main__" in l]
    assert ours, app.output
    for line in ours:
        assert LOG_LINE.match(line), line
    assert any("Database initialised at" in l for l in ours)


def test_staging_api_unknown_route_returns_json_404():
    status, headers, text = http("GET", BASE_URL + "/api/does-not-exist")
    assert status == 404
    assert headers.get("Content-Type", "").startswith("application/json")
    assert json.loads(text) == {"error": "Not Found"}


def test_staging_health_wrong_method_returns_json_405():
    status, headers, text = http("POST", BASE_URL + "/health", body=b"{}",
                                 headers={"Content-Type": "application/json"})
    assert status == 405
    assert json.loads(text) == {"error": "Method Not Allowed"}


def test_staging_unknown_page_returns_html_404():
    status, headers, text = http("GET", BASE_URL + "/no-such-page")
    assert status == 404
    assert "text/html" in headers.get("Content-Type", "")


def test_unhandled_exception_is_logged_and_hidden_from_client(tmp_path, factory, caplog):
    app = factory.create_app({"TESTING": False, "DATABASE": str(tmp_path / "e.db")})

    @app.route("/api/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    @app.route("/boom-page")
    def boom_page():
        raise RuntimeError("secret internal detail")

    client = app.test_client()
    with caplog.at_level(logging.ERROR):
        resp = client.get("/api/boom")
        page = client.get("/boom-page")
    assert resp.status_code == 500
    assert resp.get_json() == {"error": "Internal server error"}
    assert b"secret internal detail" not in resp.data
    assert b"Traceback" not in resp.data
    assert page.status_code == 500
    assert page.data == b"Internal server error"
    logged = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("/api/boom" in r.getMessage() and r.exc_info for r in logged)
    assert any("secret internal detail" in str(r.exc_info[1]) for r in logged if r.exc_info)


def test_health_returns_503_when_database_unavailable(tmp_path, factory, caplog):
    db = tmp_path / "gone.db"
    app = factory.create_app({"TESTING": True, "DATABASE": str(db)})
    os.remove(db)  # table no longer exists -> sqlite3.Error in ping
    with caplog.at_level(logging.ERROR):
        resp = app.test_client().get("/health")
    assert resp.status_code == 503
    assert resp.get_json() == {"status": "error", "database": "unavailable"}
    assert any("Health check failed" in r.getMessage() for r in caplog.records)


def test_oversized_body_rejected_with_json_413(tmp_path, factory):
    app = factory.create_app({"TESTING": True, "DATABASE": str(tmp_path / "b.db")})

    @app.route("/api/echo", methods=["POST"])
    def echo():
        from flask import request

        return {"n": len(request.get_data())}

    resp = app.test_client().post("/api/echo", data=b"x" * (20 * 1024))
    assert resp.status_code == 413
    assert resp.get_json() == {"error": "Request Entity Too Large"}


def test_unopenable_database_exits_with_code_1_and_logs(tmp_path):
    # A directory cannot be opened as a SQLite database file.
    bad = tmp_path / "is_a_directory"
    bad.mkdir()
    result = run_app_to_exit(clean_env(CALCULATOR_DB_PATH=str(bad),
                                       CALCULATOR_PORT=str(free_port())))
    assert result.returncode == 1, result.stderr
    assert "Could not initialise database" in result.stderr
    assert "Traceback" not in result.stderr


# ================================================== 4. README setup + tests
def test_readme_explains_setup_run_and_tests():
    text = read("README.md")
    lower = text.lower()
    assert "## setup" in lower
    assert "python -m venv venv" in text
    assert "pip install -r requirements.txt" in text
    assert "venv\\Scripts\\Activate.ps1" in text and "source venv/bin/activate" in text
    assert "python app.py" in text
    assert "## running tests" in lower
    assert "python -m pytest" in text
    assert "/health" in text
    for name in ENV_NAMES:
        assert name in text, name
    assert ".env.example" in text


def test_readme_project_structure_matches_files_on_disk():
    text = read("README.md")
    block = text.split("## Project structure", 1)[1].split("```", 2)[1]
    entries = [ln.split("#", 1)[0].strip() for ln in block.splitlines()]
    entries = [e for e in entries if e]
    assert len(entries) >= 8
    for entry in entries:
        assert os.path.exists(os.path.join(PROJECT_ROOT, entry.rstrip("/"))), entry


def test_requirements_file_lists_runtime_and_test_dependencies():
    reqs = read("requirements.txt").lower()
    assert re.search(r"^flask\b", reqs, flags=re.M)
    assert re.search(r"^pytest\b", reqs, flags=re.M)


# ================================================== 5. initial automated tests pass
def test_initial_automated_test_suite_passes():
    for name in ("test_config.py", "test_database.py", "test_app.py"):
        assert os.path.isfile(os.path.join(PROJECT_ROOT, "tests", name)), name
    cmd = [
        sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider",
        "--ignore=tests/acceptance", "--base-url", BASE_URL,
    ]
    result = subprocess.run(cmd, cwd=PROJECT_ROOT, env=clean_env(),
                            capture_output=True, text=True, timeout=300)
    tail = (result.stdout + result.stderr)[-3000:]
    assert result.returncode == 0, tail
    match = re.search(r"(\d+) passed", result.stdout)
    assert match and int(match.group(1)) >= 20, tail
    assert not re.search(r"\d+ (failed|errors?)\b", result.stdout), tail
