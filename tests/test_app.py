"""Tests for the Flask app: start-up, health check, logging and errors."""
from __future__ import annotations

import logging
import os
import sqlite3

import flask
import pytest

import app as app_module
import database

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# --- application factory -------------------------------------------------

def test_create_app_returns_flask_app_and_creates_db(app, db_path):
    assert isinstance(app, flask.Flask)
    assert app.config["DATABASE"] == db_path
    assert app.config["MAX_CONTENT_LENGTH"] == 16 * 1024
    assert os.path.isfile(db_path)


def test_create_app_uses_env_db_path(monkeypatch, tmp_path):
    path = str(tmp_path / "from_env.db")
    monkeypatch.setenv("CALCULATOR_DB_PATH", path)
    application = app_module.create_app()
    assert application.config["DATABASE"] == path
    assert os.path.isfile(path)


def test_test_config_overrides_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CALCULATOR_DB_PATH", str(tmp_path / "env.db"))
    override = str(tmp_path / "override.db")
    application = app_module.create_app({"DATABASE": override})
    assert application.config["DATABASE"] == override


def test_debug_is_off(app):
    assert app.debug is False


# --- routes --------------------------------------------------------------

def test_index_returns_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert 'class="app"' in response.get_data(as_text=True)


def test_static_files_are_served(client):
    for name in ("style.css", "script.js"):
        response = client.get("/static/" + name)
        assert response.status_code == 200
        response.close()


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "database": "ok"}


def test_health_reports_database_unavailable(client, monkeypatch):
    def broken_ping(_path):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(database, "ping", broken_ping)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "error", "database": "unavailable"}


# --- error handling ------------------------------------------------------

def test_unknown_api_route_returns_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Not Found"}


def test_wrong_method_on_health_returns_json_405(client):
    response = client.post("/health")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}


def test_oversized_api_body_returns_json_413(app):
    @app.route("/api/echo", methods=["POST"])
    def echo():
        return flask.jsonify(size=len(flask.request.get_data()))

    response = app.test_client().post(
        "/api/echo", data=b"x" * (16 * 1024 + 1), content_type="application/octet-stream"
    )
    assert response.status_code == 413
    assert response.get_json() == {"error": "Request Entity Too Large"}


def test_unknown_page_returns_html_404(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.mimetype == "text/html"
    assert response.get_json(silent=True) is None


def test_unhandled_api_exception_returns_generic_json_500(app, caplog):
    @app.route("/api/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    with caplog.at_level(logging.ERROR):
        response = app.test_client().get("/api/boom")

    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error"}
    body = response.get_data(as_text=True)
    assert "Traceback" not in body
    assert "RuntimeError" not in body
    assert "secret internal detail" not in body

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors
    assert any(r.exc_info and r.exc_info[0] is RuntimeError for r in errors)


def test_unhandled_page_exception_returns_plain_text_500(app):
    @app.route("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    response = app.test_client().get("/boom")
    assert response.status_code == 500
    assert response.mimetype == "text/plain"
    assert response.get_data(as_text=True) == "Internal server error"


# --- logging -------------------------------------------------------------

def test_configure_logging_sets_level_and_is_idempotent(restore_root_logger):
    root = restore_root_logger
    app_module.configure_logging("DEBUG")
    assert root.level == logging.DEBUG
    count = len(root.handlers)
    assert count >= 1
    app_module.configure_logging("WARNING")
    assert len(root.handlers) == count
    assert root.level == logging.WARNING


def test_configure_logging_adds_handler_when_none(restore_root_logger):
    root = restore_root_logger
    for handler in list(root.handlers):
        root.removeHandler(handler)
    app_module.configure_logging("INFO")
    assert len(root.handlers) == 1
    app_module.configure_logging("INFO")
    assert len(root.handlers) == 1


# --- main() start-up -----------------------------------------------------

def test_main_runs_with_env_config(monkeypatch, tmp_path, restore_root_logger):
    captured = {}

    def fake_run(self, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(flask.Flask, "run", fake_run)
    db = str(tmp_path / "main.db")
    monkeypatch.setenv("CALCULATOR_DB_PATH", db)
    monkeypatch.setenv("CALCULATOR_PORT", "5055")

    app_module.main()

    assert captured == {"host": "127.0.0.1", "port": 5055, "debug": False}
    assert os.path.isfile(db)


def test_main_exits_with_code_2_on_bad_config(monkeypatch, capsys):
    monkeypatch.setattr(flask.Flask, "run", lambda self, **kw: pytest.fail("must not run"))
    monkeypatch.setenv("CALCULATOR_PORT", "bad")
    with pytest.raises(SystemExit) as excinfo:
        app_module.main()
    assert excinfo.value.code == 2
    assert "CALCULATOR_PORT" in capsys.readouterr().err


# --- static checks / docs ------------------------------------------------

@pytest.mark.parametrize("filename", ["app.py", "config.py", "database.py", "calculator.py"])
def test_no_eval_or_exec(filename):
    with open(os.path.join(PROJECT_ROOT, filename), encoding="utf-8") as handle:
        source = handle.read()
    assert "eval(" not in source
    assert "exec(" not in source


def test_readme_documents_setup_run_and_tests():
    with open(os.path.join(PROJECT_ROOT, "README.md"), encoding="utf-8") as handle:
        text = handle.read()
    for snippet in (
        "Setup",
        "Configuration",
        "Run",
        "Health check",
        "Running tests",
        "pip install -r requirements.txt",
        "python app.py",
        "python -m pytest",
    ):
        assert snippet in text
