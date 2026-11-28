"""Static checks for the project deliverables (REQ-008).

``requirements.txt`` must stay minimal (Flask and pytest only), and the README
must describe the features, installation, running the app, running the tests
and where the database is stored. No server or network is used.
"""
import os
import re

import config

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED_REQUIREMENTS = {"flask", "pytest"}


def _read(name):
    with open(os.path.join(PROJECT_ROOT, name), encoding="utf-8") as handle:
        return handle.read()


def _requirement_names():
    names = []
    for line in _read("requirements.txt").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        assert match, f"unparseable requirement line: {line!r}"
        names.append(match.group(0).lower())
    return names


def _section(text, heading):
    """Return the body of the ``## heading`` section (up to the next h2)."""
    marker = f"\n## {heading}\n"
    assert marker in text, f"missing section: {heading}"
    body = text.split(marker, 1)[1]
    return re.split(r"\n## ", body, maxsplit=1)[0]


# --- requirements.txt ----------------------------------------------------

def test_requirements_has_exactly_flask_and_pytest():
    names = _requirement_names()
    assert len(names) == 2, names
    assert sorted(names) == ["flask", "pytest"]


def test_requirements_has_no_extra_dependencies():
    extra = set(_requirement_names()) - ALLOWED_REQUIREMENTS
    assert not extra, f"unexpected dependencies: {sorted(extra)}"


# --- README --------------------------------------------------------------

def test_readme_has_features_section_listing_operations_and_keys():
    features = _section(_read("README.md"), "Features")
    for token in ("+", "-", "×", "÷", "%", "AC", "DEL", "=", "decimal", "history"):
        assert token in features, token


def test_readme_has_install_run_and_test_instructions():
    text = _read("README.md")
    for snippet in (
        "pip install -r requirements.txt",
        "python app.py",
        "http://127.0.0.1:5000/",
        "python -m pytest",
    ):
        assert snippet in text, snippet


def test_readme_quick_start_comes_before_requirements():
    text = _read("README.md")
    assert text.index("## Features") < text.index("## Quick start") < text.index("## Requirements")


def test_readme_explains_where_database_is_stored():
    database = _section(_read("README.md"), "Database")
    assert "calculator.db" in database
    assert "CALCULATOR_DB_PATH" in database
    assert "project folder" in database


def test_readme_has_no_status_progress_note():
    assert "> Status:" not in _read("README.md")


def test_readme_has_no_orphaned_h3_before_first_h2():
    text = _read("README.md")
    first_h2 = text.index("\n## ")
    assert "\n### " not in text[:first_h2]


def test_documented_default_database_location_matches_code():
    path = config.DEFAULT_DB_PATH
    assert os.path.basename(path) == "calculator.db"
    assert os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(PROJECT_ROOT)


# --- additional edge / regression checks ---------------------------------

def test_requirements_has_no_duplicate_entries():
    names = _requirement_names()
    assert len(names) == len(set(names)), names


def test_requirements_lines_are_plain_specifiers():
    # No URLs, editable installs, or nested -r includes: keep it minimal.
    for line in _read("requirements.txt").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        assert not line.startswith("-"), line
        assert "://" not in line, line
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\s*([<>=!~]=?[^,\s]+\s*(,\s*[<>=!~]=?[^,\s]+\s*)*)?", line), line


def test_readme_run_section_has_command_and_url():
    run = _section(_read("README.md"), "Run")
    assert "python app.py" in run
    assert "http://127.0.0.1:5000/" in run


def test_readme_running_tests_section_has_pytest_command():
    assert "python -m pytest" in _section(_read("README.md"), "Running tests")


def test_readme_setup_section_has_pip_install():
    assert "pip install -r requirements.txt" in _section(_read("README.md"), "Setup")


def test_readme_quick_start_has_install_and_run():
    quick = _section(_read("README.md"), "Quick start")
    assert quick.index("pip install -r requirements.txt") < quick.index("python app.py")
    assert "http://127.0.0.1:5000/" in quick


def test_readme_internal_setup_anchor_resolves():
    text = _read("README.md")
    if "(#setup)" in text:
        assert "\n## Setup\n" in text


def test_readme_code_fences_are_balanced():
    fences = [l for l in _read("README.md").splitlines() if l.strip().startswith("```")]
    assert len(fences) % 2 == 0, len(fences)
