"""Acceptance tests for task #47 / REQ-008: requirements.txt and README.

Independently checks that:

* ``requirements.txt`` exists, lists Flask and pytest only (minimal deps),
  and the application code imports nothing else outside the standard library,
* the installed packages satisfy the pinned ranges,
* ``README.md`` documents features, installation, running, tests and the
  database location, and what it documents is true (defaults, files, URLs),
* the documented run instruction ``python app.py`` really starts the server
  and creates the database file,
* the documented API examples work on the staging server,
* the documented test command ``python -m pytest`` passes.
"""
from __future__ import annotations

import ast
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import json

import pytest

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
README = os.path.join(PROJECT_ROOT, "README.md")
REQUIREMENTS = os.path.join(PROJECT_ROOT, "requirements.txt")
BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")
APP_MODULES = ("app.py", "config.py", "database.py", "calculator.py")


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _requirements():
    reqs = []
    for line in _read(REQUIREMENTS).splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            reqs.append(line)
    return reqs


def _req_name(spec):
    return re.split(r"[<>=!~\[; ]", spec, maxsplit=1)[0].strip().lower()


def _sections(text):
    """Map lower-cased heading text -> body until the next heading."""
    parts = {}
    current = None
    for line in text.splitlines():
        match = re.match(r"^#{1,6}\s+(.*)$", line)
        if match:
            current = match.group(1).strip().lower()
            parts[current] = ""
        elif current is not None:
            parts[current] += line + "\n"
    return parts


# --------------------------------------------------------------------------
# requirements.txt
# --------------------------------------------------------------------------

def test_requirements_txt_lists_only_flask_and_pytest():
    assert os.path.isfile(REQUIREMENTS)
    names = sorted(_req_name(r) for r in _requirements())
    assert names == ["flask", "pytest"], names


def test_app_code_imports_only_stdlib_flask_and_local_modules():
    stdlib = set(getattr(sys, "stdlib_module_names", ())) or {
        "os", "sys", "re", "json", "logging", "sqlite3", "typing",
        "decimal", "datetime", "__future__", "contextlib", "threading",
    }
    local = {os.path.splitext(m)[0] for m in APP_MODULES}
    allowed = stdlib | local | {"flask", "werkzeug", "__future__"}
    for module in APP_MODULES:
        tree = ast.parse(_read(os.path.join(PROJECT_ROOT, module)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                roots = [node.module.split(".")[0]]
            else:
                continue
            for root in roots:
                assert root in allowed, f"{module} imports third-party {root!r}"


def _version_tuple(text):
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def test_installed_packages_satisfy_requirements():
    from importlib import metadata

    for spec in _requirements():
        name = _req_name(spec)
        installed = _version_tuple(metadata.version(name))
        for op, ver in re.findall(r"(>=|<=|==|<|>)\s*([\d.]+)", spec):
            want = _version_tuple(ver)
            n = max(len(installed), len(want))
            a = installed + (0,) * (n - len(installed))
            b = want + (0,) * (n - len(want))
            ok = {">=": a >= b, "<=": a <= b, "==": a == b, "<": a < b, ">": a > b}[op]
            assert ok, f"{name} {installed} does not satisfy {spec}"


# --------------------------------------------------------------------------
# README content
# --------------------------------------------------------------------------

def test_readme_has_features_section():
    sections = _sections(_read(README))
    assert "features" in sections
    body = sections["features"]
    for item in ("+", "-", "×", "÷", "%", "history", "Cannot divide by zero",
                 "Invalid expression", "768px"):
        assert item in body, item


def test_readme_installation_instructions():
    text = _read(README)
    assert "pip install -r requirements.txt" in text
    sections = _sections(text)
    assert any("setup" in h or "install" in h for h in sections)
    assert "python -m venv venv" in text


def test_readme_run_instructions_and_url():
    text = _read(README)
    sections = _sections(text)
    assert "run" in sections
    assert "python app.py" in sections["run"]
    assert "http://127.0.0.1:5000/" in sections["run"]
    assert "python app.py" in sections["quick start"]


def test_readme_test_instructions():
    sections = _sections(_read(README))
    heading = next(h for h in sections if "test" in h and "running" in h)
    assert "python -m pytest" in sections[heading]


def test_readme_database_location_matches_code():
    import config

    sections = _sections(_read(README))
    heading = next(h for h in sections if "database" in h and "stored" in h)
    body = sections[heading]
    assert "calculator.db" in body and "CALCULATOR_DB_PATH" in body
    # The documented default really is calculator.db next to app.py.
    assert os.path.normcase(config.DEFAULT_DB_PATH) == os.path.normcase(
        os.path.join(PROJECT_ROOT, "calculator.db")
    )
    assert config.load_config({})["DATABASE"] == config.DEFAULT_DB_PATH
    assert config.load_config({"CALCULATOR_DB_PATH": "x.db"})["DATABASE"] == "x.db"
    # Documented as git-ignored.
    gitignore = _read(os.path.join(PROJECT_ROOT, ".gitignore"))
    assert "calculator.db" in gitignore or "*.db" in gitignore


def test_readme_documented_defaults_match_config():
    import config

    cfg = config.load_config({})
    assert cfg["HOST"] == "127.0.0.1"
    assert cfg["PORT"] == 5000
    assert cfg["LOG_LEVEL"] == "INFO"
    text = _read(README)
    for var in ("CALCULATOR_DB_PATH", "CALCULATOR_HOST", "CALCULATOR_PORT",
                "CALCULATOR_LOG_LEVEL"):
        assert var in text


def test_readme_project_structure_files_exist():
    text = _read(README)
    block = text.split("## Project structure", 1)[1].split("```", 2)[1]
    for line in block.splitlines():
        entry = line.split("#", 1)[0].strip()
        if not entry:
            continue
        assert os.path.exists(os.path.join(PROJECT_ROOT, entry.rstrip("/"))), entry


def test_pytest_ini_limits_discovery_to_tests():
    ini = _read(os.path.join(PROJECT_ROOT, "pytest.ini"))
    assert re.search(r"testpaths\s*=\s*tests", ini)


# --------------------------------------------------------------------------
# Documented workflows really work
# --------------------------------------------------------------------------

def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _get_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_python_app_py_starts_server_and_persists_across_restart(tmp_path):
    db_path = tmp_path / "nested" / "calc.db"
    port = _free_port()
    env = dict(os.environ)
    env.update(CALCULATOR_DB_PATH=str(db_path), CALCULATOR_PORT=str(port),
               CALCULATOR_HOST="127.0.0.1", PYTHONDONTWRITEBYTECODE="1")
    url = f"http://127.0.0.1:{port}"

    def start():
        return subprocess.Popen(
            [sys.executable, "app.py"], cwd=PROJECT_ROOT, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def wait_ready():
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                return _get_json(url + "/health")
            except Exception:
                time.sleep(0.2)
        pytest.fail("python app.py did not start serving")

    proc = start()
    try:
        assert wait_ready() == (200, {"status": "ok", "database": "ok"})
        assert db_path.is_file(), "database file not created on first start"
        status, body = _get_json(url + "/api/calculate", "POST", {"expression": "2+3"})
        assert (status, body) == (200, {"expression": "2+3", "result": "5"})
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    proc = start()
    try:
        wait_ready()
        status, history = _get_json(url + "/api/history")
        assert status == 200
        assert [(e["expression"], e["result"]) for e in history] == [("2+3", "5")]
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_readme_api_examples_work_on_staging():
    import requests

    try:
        health = requests.get(BASE_URL + "/health", timeout=5)
    except Exception:
        pytest.fail(f"staging server not reachable at {BASE_URL}")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "database": "ok"}

    assert requests.get(BASE_URL + "/", timeout=10).status_code == 200
    assert requests.delete(BASE_URL + "/api/history", timeout=10).json() == {"success": True}
    ok = requests.post(BASE_URL + "/api/calculate", json={"expression": "2+3"}, timeout=10)
    assert ok.status_code == 200 and ok.json() == {"expression": "2+3", "result": "5"}
    ok = requests.post(BASE_URL + "/api/calculate", json={"expression": "12×3+4"}, timeout=10)
    assert ok.json() == {"expression": "12×3+4", "result": "40"}
    err = requests.post(BASE_URL + "/api/calculate", json={"expression": "8÷0"}, timeout=10)
    assert err.status_code == 400 and err.json() == {"error": "Cannot divide by zero"}
    bad = requests.post(BASE_URL + "/api/calculate", json={"expression": "5+"}, timeout=10)
    assert bad.status_code == 400 and bad.json() == {"error": "Invalid expression"}

    history = requests.get(BASE_URL + "/api/history", timeout=10).json()
    assert [(e["expression"], e["result"]) for e in history] == [
        ("12×3+4", "40"), ("2+3", "5")
    ]
    for entry in history:
        assert set(entry) == {"id", "expression", "result", "created_at"}

    assert requests.delete(BASE_URL + "/api/history", timeout=10).json() == {"success": True}
    assert requests.get(BASE_URL + "/api/history", timeout=10).json() == []


def test_python_m_pytest_documented_command_passes():
    """``python -m pytest`` as documented, excluding the acceptance folder
    (which contains this file and is run separately by the orchestrator)."""
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--ignore", os.path.join("tests", "acceptance"), "--base-url", BASE_URL],
        cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, timeout=900,
    )
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]
