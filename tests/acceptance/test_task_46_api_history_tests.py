"""Acceptance tests for task #46 / REQ-007: API and history persistence tests.

The deliverable is ``tests/test_app.py``. These tests check, independently of
the developer's claims, that:

* ``tests/test_app.py`` uses ``create_app`` with a ``tmp_path`` database and
  exercises every endpoint, including error paths,
* the suite really detects broken behaviour: copies of the application are
  mutated one rule at a time and ``tests/test_app.py`` must fail against each
  mutant (and pass against an unmodified copy),
* the persistence tests (two app instances on one database file) pass, and
  detect an app that loses data on restart,
* ``python -m pytest`` passes,
* the documented API behaviour holds in-process and on the staging server.
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys

import pytest

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
APP_TEST_FILE = os.path.join(PROJECT_ROOT, "tests", "test_app.py")
BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")

INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"

APP_FILES = ("app.py", "config.py", "database.py", "calculator.py", "README.md")
APP_DIRS = ("templates", "static")


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _test_names(source):
    tree = ast.parse(source)
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]


def _string_constants(source):
    tree = ast.parse(source)
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


# --------------------------------------------------------------------------
# Running tests/test_app.py against (mutated) copies of the application
# --------------------------------------------------------------------------

def _make_project(tmp_path, mutations=None):
    """Copy the app into tmp_path/proj, applying {filename: (old, new)}."""
    project = tmp_path / "proj"
    (project / "tests").mkdir(parents=True)
    for name in APP_FILES:
        shutil.copyfile(os.path.join(PROJECT_ROOT, name), project / name)
    for name in APP_DIRS:
        shutil.copytree(os.path.join(PROJECT_ROOT, name), project / name)
    for name in ("__init__.py", "conftest.py", "test_app.py"):
        shutil.copyfile(os.path.join(PROJECT_ROOT, "tests", name), project / "tests" / name)
    for filename, (old, new) in (mutations or {}).items():
        target = project / filename
        source = target.read_text(encoding="utf-8")
        assert old in source, f"mutation target not found in {filename}: {old!r}"
        target.write_text(source.replace(old, new, 1), encoding="utf-8")
    (project / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    e2e: e2e\n    gui: gui\n    acceptance: acceptance\n",
        encoding="utf-8",
    )
    return project


def _run_app_tests(project, extra_args=()):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(project)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in ("CALCULATOR_DB_PATH", "CALCULATOR_PORT", "CALCULATOR_HOST", "CALCULATOR_LOG_LEVEL"):
        env.pop(name, None)
    return subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "-c", str(project / "pytest.ini"), "--rootdir", str(project),
            str(project / "tests" / "test_app.py"), *extra_args,
        ],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


# --------------------------------------------------------------------------
# Criterion 1: every endpoint is covered, including error paths
# --------------------------------------------------------------------------

def test_test_app_uses_create_app_with_tmp_path_database():
    source = _read(APP_TEST_FILE)
    conftest = _read(os.path.join(PROJECT_ROOT, "tests", "conftest.py"))
    assert "create_app" in source
    assert "tmp_path" in source
    # The shared fixtures build the app from a tmp_path database too.
    assert "tmp_path" in conftest and '"DATABASE"' in conftest
    assert "DATABASE" in source


@pytest.mark.parametrize(
    "description, required",
    [
        ("GET /", ['client.get("/")']),
        ("POST /api/calculate", ["/api/calculate", "client.post("]),
        ("GET /api/history", ['client.get("/api/history")']),
        ("DELETE /api/history", ['client.delete("/api/history")']),
        ("GET /health", ['client.get("/health")']),
        ("400 error status", ["status_code == 400"]),
        ("405 wrong method", ["status_code == 405"]),
        ("404 unknown API route", ["status_code == 404"]),
        ("503 database unavailable", ["status_code == 503"]),
    ],
)
def test_test_app_mentions_every_endpoint_and_error_path(description, required):
    source = _read(APP_TEST_FILE)
    for snippet in required:
        assert snippet in source, f"{description}: {snippet!r} not found in tests/test_app.py"


def test_test_app_checks_both_error_messages_and_saved_only_on_success():
    source = _read(APP_TEST_FILE)
    names = _test_names(source)
    assert "DIV_ZERO" in source and "INVALID" in source
    assert any("not_saved" in n or "not_persisted" in n for n in names), names
    assert any("saved" in n for n in names), names
    assert any("newest_first" in n or "order" in n for n in names), names
    assert any("delete" in n for n in names), names
    assert any("persist" in n for n in names), names


def test_test_app_passes_against_unmodified_copy(tmp_path):
    proc = _run_app_tests(_make_project(tmp_path))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert " passed" in proc.stdout


APP_MUTANTS = {
    # GET / no longer renders the calculator page.
    "index_page": ("app.py", ('return render_template("index.html")', 'return "ok"')),
    # Successful calculations are not saved.
    "success_not_saved": (
        "app.py",
        ('        database.add_entry(app.config["DATABASE"], expression, result)\n', ""),
    ),
    # Failed calculations are saved too.
    "error_saved": (
        "app.py",
        (
            "        except calculator.CalculationError as exc:\n",
            "        except calculator.CalculationError as exc:\n"
            "            database.add_entry(app.config[\"DATABASE\"], expression, \"ERR\")\n",
        ),
    ),
    # Calculation errors return 200 instead of 400.
    "error_status": ("app.py", ("return jsonify(error=str(exc)), 400", "return jsonify(error=str(exc)), 200")),
    # Calculation error message replaced.
    "error_message": ("app.py", ("return jsonify(error=str(exc)), 400", 'return jsonify(error="Error"), 400')),
    # Bad request bodies get a different error.
    "bad_body_message": (
        "app.py",
        ("return jsonify(error=calculator.INVALID), 400", 'return jsonify(error="Bad request"), 400'),
    ),
    # Bad request bodies crash / are accepted (missing type check).
    "bad_body_type_check": (
        "app.py",
        (
            'if not isinstance(data, dict) or not isinstance(data.get("expression"), str):',
            "if data is None:",
        ),
    ),
    # Expression is no longer trimmed.
    "no_strip": ("app.py", ('expression = data["expression"].strip()', 'expression = data["expression"]')),
    # Success response missing the expression.
    "success_body": (
        "app.py",
        ("return jsonify(expression=expression, result=result)", "return jsonify(result=result)"),
    ),
    # DELETE returns the wrong body.
    "delete_body": ("app.py", ("return jsonify(success=True)", "return jsonify(success=False)")),
    # DELETE does not actually delete.
    "delete_noop": ("database.py", ('conn.execute("DELETE FROM history")', 'conn.execute("SELECT 1")')),
    # History order reversed (oldest first).
    "history_order": ("database.py", ('" ORDER BY id DESC LIMIT ?"', '" ORDER BY id ASC LIMIT ?"')),
    # History no longer limited to 50.
    "history_limit": ("database.py", ("DEFAULT_HISTORY_LIMIT = 50", "DEFAULT_HISTORY_LIMIT = 1000")),
    # Health check reports the wrong body.
    "health_body": ("app.py", ('return jsonify(status="ok", database="ok")', 'return jsonify(status="ok")')),
    # Health check no longer reports 503.
    "health_503": ("app.py", ('database="unavailable"), 503', 'database="unavailable"), 200')),
    # Data is wiped whenever a new app instance starts.
    "wiped_on_restart": (
        "database.py",
        (
            'current = int(conn.execute("PRAGMA user_version").fetchone()[0])',
            'conn.execute("DROP TABLE IF EXISTS history"); current = 0',
        ),
    ),
    # JSON error handler for /api paths removed (HTML 404/405 instead of JSON).
    "json_http_errors": ("app.py", ("if _is_json_path(request.path):\n            return jsonify(error=error.name), error.code", "if False:\n            return jsonify(error=error.name), error.code")),
}


@pytest.mark.parametrize("mutant", sorted(APP_MUTANTS))
def test_test_app_detects_broken_api(tmp_path, mutant):
    filename, change = APP_MUTANTS[mutant]
    proc = _run_app_tests(_make_project(tmp_path, {filename: change}))
    assert proc.returncode != 0, (
        f"tests/test_app.py did not detect mutant {mutant!r}\n{proc.stdout}"
    )
    assert "failed" in proc.stdout or "error" in proc.stdout.lower()


# --- independent in-process behaviour check ------------------------------

def _new_client(path):
    import app as app_module
    return app_module.create_app({"TESTING": True, "DATABASE": path}).test_client()


def test_inprocess_every_endpoint_and_error_path(tmp_path):
    client = _new_client(str(tmp_path / "check.db"))

    page = client.get("/")
    assert page.status_code == 200 and page.mimetype == "text/html"

    assert client.get("/health").get_json() == {"status": "ok", "database": "ok"}
    assert client.get("/api/history").get_json() == []

    ok = client.post("/api/calculate", json={"expression": " 12×3+4 "})
    assert ok.status_code == 200
    assert ok.get_json() == {"expression": "12×3+4", "result": "40"}

    for expression, message in (("8÷0", DIV_ZERO), ("5+", INVALID), ("", INVALID)):
        bad = client.post("/api/calculate", json={"expression": expression})
        assert bad.status_code == 400
        assert bad.get_json() == {"error": message}
    for kwargs in ({"json": {}}, {"json": {"expression": 3}}, {"data": "x", "content_type": "text/plain"}):
        bad = client.post("/api/calculate", **kwargs)
        assert bad.status_code == 400
        assert bad.get_json() == {"error": INVALID}

    assert client.post("/api/calculate", json={"expression": "1+1"}).status_code == 200
    history = client.get("/api/history").get_json()
    assert [(e["expression"], e["result"]) for e in history] == [("1+1", "2"), ("12×3+4", "40")]

    assert client.get("/api/calculate").status_code == 405
    assert client.get("/api/nope").get_json() == {"error": "Not Found"}

    deleted = client.delete("/api/history")
    assert deleted.status_code == 200 and deleted.get_json() == {"success": True}
    assert client.get("/api/history").get_json() == []


# --------------------------------------------------------------------------
# Criterion 2: persistence test passes
# --------------------------------------------------------------------------

def test_test_app_has_two_instance_persistence_test():
    source = _read(APP_TEST_FILE)
    tree = ast.parse(source)
    funcs = {
        node.name: ast.get_source_segment(source, node)
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    assert "test_history_persists_across_two_app_instances" in funcs
    body = funcs["test_history_persists_across_two_app_instances"]
    assert "tmp_path" in body
    assert body.count("_new_app(path)") >= 2, body


def test_persistence_tests_pass(tmp_path):
    proc = _run_app_tests(_make_project(tmp_path), ("-k", "persist or across_instances"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "3 passed" in proc.stdout, proc.stdout


def test_persistence_tests_detect_data_loss_on_restart(tmp_path):
    filename, change = APP_MUTANTS["wiped_on_restart"]
    proc = _run_app_tests(
        _make_project(tmp_path, {filename: change}), ("-k", "persist or across_instances")
    )
    assert proc.returncode != 0, proc.stdout
    assert "failed" in proc.stdout


def test_inprocess_history_persists_across_app_instances(tmp_path):
    path = str(tmp_path / "persist.db")
    first = _new_client(path)
    assert first.post("/api/calculate", json={"expression": "6*7"}).status_code == 200
    assert first.post("/api/calculate", json={"expression": "8/0"}).status_code == 400
    assert first.post("/api/calculate", json={"expression": "2+3"}).status_code == 200
    before = first.get("/api/history").get_json()

    second = _new_client(path)
    after = second.get("/api/history").get_json()
    assert after == before
    assert [(e["expression"], e["result"]) for e in after] == [("2+3", "5"), ("6*7", "42")]

    assert second.delete("/api/history").get_json() == {"success": True}
    assert _new_client(path).get("/api/history").get_json() == []


# --------------------------------------------------------------------------
# Criterion 3: `python -m pytest` passes
# --------------------------------------------------------------------------

def test_test_app_file_passes():
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         os.path.join("tests", "test_app.py")],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert " passed" in proc.stdout and "failed" not in proc.stdout


def test_python_m_pytest_project_suite_passes():
    """Run ``python -m pytest`` (pytest.ini discovery) excluding the acceptance
    folder, which is run separately by the orchestrator and contains this file.
    Browser tests use relative URLs, so the staging base URL is passed on."""
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--ignore", os.path.join("tests", "acceptance"), "--base-url", BASE_URL],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=900,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out[-4000:]
    assert " passed" in proc.stdout
    assert " failed" not in proc.stdout and " error" not in proc.stdout


# --- staging server check -------------------------------------------------

def _staging_available():
    try:
        import requests
        return requests.get(BASE_URL + "/health", timeout=5).status_code == 200
    except Exception:
        return False


@pytest.mark.e2e
def test_staging_every_endpoint_and_persistence():
    import requests
    if not _staging_available():
        pytest.fail(f"staging server not reachable at {BASE_URL}")

    page = requests.get(BASE_URL + "/", timeout=10)
    assert page.status_code == 200 and "text/html" in page.headers["Content-Type"]

    assert requests.delete(BASE_URL + "/api/history", timeout=10).json() == {"success": True}
    assert requests.get(BASE_URL + "/api/history", timeout=10).json() == []

    ok = requests.post(BASE_URL + "/api/calculate", json={"expression": "12×3+4"}, timeout=10)
    assert ok.status_code == 200 and ok.json() == {"expression": "12×3+4", "result": "40"}
    err = requests.post(BASE_URL + "/api/calculate", json={"expression": "8÷0"}, timeout=10)
    assert err.status_code == 400 and err.json() == {"error": DIV_ZERO}
    bad = requests.post(BASE_URL + "/api/calculate", json={"nope": 1}, timeout=10)
    assert bad.status_code == 400 and bad.json() == {"error": INVALID}
    assert requests.post(BASE_URL + "/api/calculate", json={"expression": "1+1"}, timeout=10).status_code == 200

    # Reload: entries persisted, newest first, the error was not saved.
    history = requests.get(BASE_URL + "/api/history", timeout=10).json()
    assert [(e["expression"], e["result"]) for e in history] == [("1+1", "2"), ("12×3+4", "40")]

    assert requests.delete(BASE_URL + "/api/history", timeout=10).json() == {"success": True}
    assert requests.get(BASE_URL + "/api/history", timeout=10).json() == []
