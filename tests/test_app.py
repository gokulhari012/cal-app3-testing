"""Tests for the Flask app: start-up, health check, logging and errors."""
from __future__ import annotations

import logging
import os
import sqlite3

import flask
import pytest

import app as app_module
import calculator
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


# --- API and history persistence -----------------------------------------

HISTORY_KEYS = {"id", "expression", "result", "created_at"}


def _post_calc(client, expression):
    return client.post("/api/calculate", json={"expression": expression})


def _get_history(client):
    response = client.get("/api/history")
    assert response.status_code == 200
    assert response.is_json
    return response.get_json()


def _new_app(path):
    return app_module.create_app({"TESTING": True, "DATABASE": path})


def test_index_page_contains_calculator_and_history(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    html = response.get_data(as_text=True)
    assert 'class="app"' in html
    assert 'id="history-list"' in html
    assert 'id="history-empty"' in html


@pytest.mark.parametrize(
    "expression, expected_expression, expected_result",
    [
        ("2+3", "2+3", "5"),
        ("12×3+4", "12×3+4", "40"),
        (" 2+2 ", "2+2", "4"),
        ("7÷2", "7÷2", "3.5"),
    ],
)
def test_api_calculate_success(client, expression, expected_expression, expected_result):
    response = _post_calc(client, expression)
    assert response.status_code == 200
    assert response.is_json
    assert response.get_json() == {
        "expression": expected_expression,
        "result": expected_result,
    }


def test_api_calculate_success_is_saved(client):
    assert _post_calc(client, "12×3+4").status_code == 200
    history = _get_history(client)
    assert len(history) == 1
    entry = history[0]
    assert set(entry) == HISTORY_KEYS
    assert entry["expression"] == "12×3+4"
    assert entry["result"] == "40"
    assert isinstance(entry["id"], int)
    assert isinstance(entry["created_at"], str) and entry["created_at"]


@pytest.mark.parametrize(
    "expression, message",
    [
        ("8÷0", calculator.DIV_ZERO),
        ("8/0", calculator.DIV_ZERO),
        ("5+", calculator.INVALID),
        ("", calculator.INVALID),
        ("abc", calculator.INVALID),
        ("1" * 101, calculator.INVALID),
    ],
)
def test_api_calculate_error_paths_not_saved(client, expression, message):
    response = _post_calc(client, expression)
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json() == {"error": message}
    body = response.get_data(as_text=True)
    assert "Traceback" not in body
    assert "CalculationError" not in body
    assert _get_history(client) == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"json": {}},
        {"json": {"expression": 5}},
        {"json": {"expression": None}},
        {"json": ["1+1"]},
        {"data": "{bad", "content_type": "application/json"},
        {"data": "1+1", "content_type": "text/plain"},
    ],
    ids=["empty-object", "number", "null", "list", "malformed-json", "plain-text"],
)
def test_api_calculate_bad_body_not_saved(client, kwargs):
    response = client.post("/api/calculate", **kwargs)
    assert response.status_code == 400
    assert response.is_json
    assert response.get_json() == {"error": calculator.INVALID}
    assert _get_history(client) == []


def test_api_calculate_error_after_success_keeps_only_success(client):
    assert _post_calc(client, "1+1").status_code == 200
    assert _post_calc(client, "8÷0").status_code == 400
    assert _post_calc(client, "2+2").status_code == 200
    assert [e["result"] for e in _get_history(client)] == ["4", "2"]


def test_api_history_empty_returns_list(client):
    assert _get_history(client) == []


def test_api_history_newest_first(client):
    for expression in ("1+1", "2+2", "3+3"):
        assert _post_calc(client, expression).status_code == 200
    history = _get_history(client)
    assert [e["result"] for e in history] == ["6", "4", "2"]
    assert [e["expression"] for e in history] == ["3+3", "2+2", "1+1"]
    ids = [e["id"] for e in history]
    assert all(a > b for a, b in zip(ids, ids[1:]))


def test_api_history_limited_to_50(app, client):
    path = app.config["DATABASE"]
    for i in range(55):
        database.add_entry(path, "{}+0".format(i), str(i))
    history = _get_history(client)
    assert len(history) == 50
    assert history[0]["expression"] == "54+0"
    assert history[-1]["expression"] == "5+0"


def test_api_delete_history_clears_all(client):
    assert _post_calc(client, "1+1").status_code == 200
    assert _post_calc(client, "2+2").status_code == 200
    assert len(_get_history(client)) == 2
    response = client.delete("/api/history")
    assert response.status_code == 200
    assert response.get_json() == {"success": True}
    assert _get_history(client) == []


def test_api_delete_history_when_empty(client):
    response = client.delete("/api/history")
    assert response.status_code == 200
    assert response.get_json() == {"success": True}
    assert _get_history(client) == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/calculate"),
        ("POST", "/api/history"),
        ("PUT", "/api/history"),
    ],
)
def test_api_wrong_methods_return_json_405(client, method, path):
    response = client.open(path, method=method)
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method Not Allowed"}


def test_history_persists_across_two_app_instances(tmp_path):
    path = str(tmp_path / "persist.db")

    app_a = _new_app(path)
    client_a = app_a.test_client()
    assert _post_calc(client_a, "7*6").get_json() == {"expression": "7*6", "result": "42"}
    assert _post_calc(client_a, "2+3").status_code == 200
    history_a = _get_history(client_a)
    del client_a, app_a

    app_b = _new_app(path)
    client_b = app_b.test_client()
    history_b = _get_history(client_b)
    assert [(e["expression"], e["result"]) for e in history_b] == [
        ("2+3", "5"),
        ("7*6", "42"),
    ]
    assert history_b == history_a

    assert _post_calc(client_b, "1+1").status_code == 200
    newest = _get_history(client_b)[0]
    assert newest["expression"] == "1+1"
    assert newest["id"] > max(e["id"] for e in history_a)
    assert len(database.get_history(path)) == 3


def test_cleared_history_stays_cleared_across_instances(tmp_path):
    path = str(tmp_path / "persist.db")

    client_a = _new_app(path).test_client()
    assert _post_calc(client_a, "1+1").status_code == 200

    client_b = _new_app(path).test_client()
    assert len(_get_history(client_b)) == 1
    assert client_b.delete("/api/history").get_json() == {"success": True}

    client_c = _new_app(path).test_client()
    assert _get_history(client_c) == []


def test_failed_calculation_not_persisted_across_instances(tmp_path):
    path = str(tmp_path / "persist.db")

    client_a = _new_app(path).test_client()
    response = _post_calc(client_a, "8÷0")
    assert response.status_code == 400
    assert response.get_json() == {"error": calculator.DIV_ZERO}

    client_b = _new_app(path).test_client()
    assert _get_history(client_b) == []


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
