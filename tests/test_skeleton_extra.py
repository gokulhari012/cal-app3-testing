"""Additional QA tests for task #38 (project skeleton).

Covers gaps not exercised by the original suite: real server start-up,
fail-fast configuration, database start-up failures, logging output, a
real (unmocked) database outage on /health and repository hygiene.
"""
from __future__ import annotations

import ast
import logging
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

import flask
import pytest

import app as app_module
import config
import database

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(PROJECT_ROOT, name), encoding="utf-8") as handle:
        return handle.read()


# --- AC1: the application starts locally ---------------------------------

def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_app_starts_as_real_process_and_serves_health(tmp_path):
    port = _free_port()
    db = tmp_path / "proc.db"
    env = dict(os.environ)
    env.update(
        {
            "CALCULATOR_DB_PATH": str(db),
            "CALCULATOR_HOST": "127.0.0.1",
            "CALCULATOR_PORT": str(port),
            "CALCULATOR_LOG_LEVEL": "INFO",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, os.path.join(PROJECT_ROOT, "app.py")],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        url = "http://127.0.0.1:{}/health".format(port)
        deadline = time.monotonic() + 20
        status = body = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(url, timeout=2) as resp:
                    status, body = resp.status, resp.read().decode("utf-8")
                break
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.1)
        assert proc.poll() is None, "server exited early: {}".format(
            proc.communicate(timeout=5)[0].decode("utf-8", "replace")
        )
        assert status == 200
        assert '"status"' in body and '"ok"' in body
        assert db.is_file()
    finally:
        proc.terminate()
        try:
            output = proc.communicate(timeout=10)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            proc.kill()
            output = proc.communicate()[0].decode("utf-8", "replace")
    # Start-up log lines documented in README
    assert "Starting Student Calculator on http://127.0.0.1:{}/".format(port) in output
    assert "Database initialised at" in output


def test_main_logs_startup_url(monkeypatch, tmp_path, caplog, restore_root_logger):
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: None)
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setenv("CALCULATOR_PORT", "5099")
    with caplog.at_level(logging.INFO):
        app_module.main()
    assert any(
        "Starting Student Calculator on http://127.0.0.1:5099/" in r.getMessage()
        for r in caplog.records
    )


def test_main_never_enables_debug_even_with_flask_debug_env(
    monkeypatch, tmp_path, restore_root_logger
):
    captured = {}
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: captured.update(kw))
    monkeypatch.setenv("FLASK_DEBUG", "1")
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "d.db"))
    app_module.main()
    assert captured["debug"] is False


def test_main_honours_host_env(monkeypatch, tmp_path, restore_root_logger):
    captured = {}
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: captured.update(kw))
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "h.db"))
    monkeypatch.setenv("CALCULATOR_HOST", "localhost")
    app_module.main()
    assert captured["host"] == "localhost"
    assert captured["port"] == 5000


def test_main_exits_with_code_2_on_bad_log_level(monkeypatch, capsys):
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: pytest.fail("must not run"))
    monkeypatch.setenv("CALCULATOR_LOG_LEVEL", "LOUD")
    with pytest.raises(SystemExit) as excinfo:
        app_module.main()
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "Configuration error" in err
    assert "CALCULATOR_LOG_LEVEL" in err


@pytest.mark.parametrize(
    "exc", [sqlite3.OperationalError("unable to open database file"), OSError("denied")]
)
def test_main_exits_with_code_1_when_database_cannot_be_initialised(
    monkeypatch, tmp_path, caplog, restore_root_logger, exc
):
    def broken_init(_path):
        raise exc

    monkeypatch.setattr(database, "init_db", broken_init)
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: pytest.fail("must not run"))
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "x.db"))
    with caplog.at_level(logging.ERROR):
        with pytest.raises(SystemExit) as excinfo:
            app_module.main()
    assert excinfo.value.code == 1
    assert any("Could not initialise database" in r.getMessage() for r in caplog.records)


def test_main_exits_1_when_db_path_is_a_directory(monkeypatch, tmp_path, restore_root_logger):
    """Real failure (no mocking): the DB path points at an existing directory."""
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: pytest.fail("must not run"))
    folder = tmp_path / "iam_a_dir"
    folder.mkdir()
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(folder))
    with pytest.raises(SystemExit) as excinfo:
        app_module.main()
    assert excinfo.value.code == 1


# --- AC2: configuration from environment ---------------------------------

def test_create_app_fails_fast_on_invalid_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CALCULATOR_PORT", "99999")
    with pytest.raises(config.ConfigError):
        app_module.create_app({"DATABASE": str(tmp_path / "a.db")})


def test_create_app_uses_env_log_level(monkeypatch, tmp_path):
    monkeypatch.setenv("CALCULATOR_LOG_LEVEL", "warning")
    application = app_module.create_app({"DATABASE": str(tmp_path / "a.db")})
    assert application.config["LOG_LEVEL"] == "WARNING"
    assert application.logger.level == logging.WARNING


def test_create_app_blank_env_db_path_uses_test_config(monkeypatch, tmp_path):
    monkeypatch.setenv("CALCULATOR_DB_PATH", "   ")
    path = str(tmp_path / "t.db")
    application = app_module.create_app({"DATABASE": path})
    assert application.config["DATABASE"] == path


def test_load_config_does_not_mutate_input():
    env = {"CALCULATOR_PORT": " 6000 "}
    snapshot = dict(env)
    load = config.load_config(env)
    assert load["PORT"] == 6000
    assert env == snapshot


def test_load_config_ignores_unrelated_variables():
    cfg = config.load_config({"PORT": "1", "HOST": "evil", "LOG_LEVEL": "nope"})
    assert cfg["PORT"] == 5000
    assert cfg["HOST"] == "127.0.0.1"
    assert cfg["LOG_LEVEL"] == "INFO"


def test_config_module_does_not_import_flask():
    tree = ast.parse(_read("config.py"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "flask" not in imported
    assert "dotenv" not in imported


def test_env_example_contains_no_secrets():
    for line in _read(".env.example").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key = stripped.split("=", 1)[0].upper()
        assert key.startswith("CALCULATOR_"), key
        for word in ("SECRET", "PASSWORD", "TOKEN", "KEY"):
            assert word not in key


def test_env_example_values_are_valid_config():
    env = {}
    for line in _read(".env.example").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            env[key.strip()] = value
    cfg = config.load_config(env)
    assert cfg["HOST"] == config.DEFAULT_HOST
    assert cfg["PORT"] == config.DEFAULT_PORT
    assert cfg["LOG_LEVEL"] == config.DEFAULT_LOG_LEVEL
    assert cfg["DATABASE"] == config.DEFAULT_DB_PATH


def test_gitignore_excludes_env_and_database():
    lines = [l.strip() for l in _read(".gitignore").splitlines()]
    assert ".env" in lines
    assert "calculator.db" in lines


# --- AC3: logging and error handling --------------------------------------

def test_create_app_logs_database_initialised(tmp_path, caplog):
    path = str(tmp_path / "log.db")
    with caplog.at_level(logging.INFO):
        app_module.create_app({"DATABASE": path})
    assert any(
        "Database initialised" in r.getMessage() and path in r.getMessage()
        for r in caplog.records
    )


def test_configure_logging_uses_documented_format(restore_root_logger):
    root = restore_root_logger
    for handler in list(root.handlers):
        root.removeHandler(handler)
    app_module.configure_logging("INFO")
    assert len(root.handlers) == 1
    fmt = root.handlers[0].formatter._fmt
    assert fmt == "%(asctime)s %(levelname)s %(name)s: %(message)s"


def test_health_returns_503_when_database_file_removed(app, db_path, caplog):
    """Real outage: the history table disappears after start-up."""
    os.remove(db_path)
    with caplog.at_level(logging.ERROR):
        response = app.test_client().get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "error", "database": "unavailable"}
    assert any("Health check failed" in r.getMessage() for r in caplog.records)


def test_health_recovers_after_outage(app, db_path):
    client = app.test_client()
    os.remove(db_path)
    assert client.get("/health").status_code == 503
    database.init_db(db_path)
    assert client.get("/health").status_code == 200


def test_health_subpath_is_html_404(client):
    response = client.get("/health/extra")
    assert response.status_code == 404
    assert response.mimetype == "text/html"


@pytest.mark.parametrize("method", ["put", "delete", "patch"])
def test_health_wrong_methods_are_json_405(client, method):
    response = getattr(client, method)("/health")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}


def test_api_404_for_any_method(client):
    response = client.post("/api/calculate-nothing", json={"x": 1})
    assert response.status_code in (404, 405)
    assert response.is_json
    assert "error" in response.get_json()


def test_page_exception_is_logged_but_not_leaked(app, caplog):
    @app.route("/explode")
    def explode():
        raise ValueError("top secret path /etc/passwd")

    with caplog.at_level(logging.ERROR):
        response = app.test_client().get("/explode")
    assert response.status_code == 500
    body = response.get_data(as_text=True)
    assert "top secret" not in body
    assert "ValueError" not in body
    assert any(r.exc_info and r.exc_info[0] is ValueError for r in caplog.records)


def test_http_exception_raised_in_api_view_keeps_its_code(app):
    from werkzeug.exceptions import BadRequest

    @app.route("/api/bad")
    def bad():
        raise BadRequest()

    response = app.test_client().get("/api/bad")
    assert response.status_code == 400
    assert response.get_json() == {"error": "Bad Request"}


def test_body_at_limit_is_accepted(app):
    @app.route("/api/size", methods=["POST"])
    def size():
        return flask.jsonify(size=len(flask.request.get_data()))

    response = app.test_client().post(
        "/api/size", data=b"x" * (16 * 1024), content_type="application/octet-stream"
    )
    assert response.status_code == 200
    assert response.get_json() == {"size": 16 * 1024}


def test_json_responses_keep_unicode(app):
    @app.route("/api/uni")
    def uni():
        return flask.jsonify(expression="12×3÷4")

    body = app.test_client().get("/api/uni").get_data(as_text=True)
    assert "12×3÷4" in body


# --- AC4: README / dependencies -------------------------------------------

def test_readme_documents_env_vars_and_both_shells():
    text = _read("README.md")
    for name in ("CALCULATOR_DB_PATH", "CALCULATOR_HOST", "CALCULATOR_PORT",
                 "CALCULATOR_LOG_LEVEL", ".env.example", "/health"):
        assert name in text
    assert "PowerShell" in text and "bash" in text


def test_requirements_list_flask_and_pytest():
    reqs = _read("requirements.txt").lower()
    assert "flask" in reqs
    assert "pytest" in reqs


def test_pytest_ini_limits_discovery_to_tests():
    assert "testpaths = tests" in _read("pytest.ini")
