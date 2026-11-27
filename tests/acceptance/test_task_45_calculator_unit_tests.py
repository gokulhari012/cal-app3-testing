"""Acceptance tests for task #45 / REQ-007: unit tests for the calculator engine.

The deliverable is ``tests/test_calculator.py``. These tests check that:

* the file exists and contains tests for every case in PRD FR1
  ("Safe calculation engine"),
* the suite really detects broken behaviour: a copy of ``calculator.py`` is
  mutated one PRD rule at a time, and ``tests/test_calculator.py`` must fail
  against each mutant (and pass against the unmodified copy),
* ``tests/test_calculator.py`` passes against the real engine,
* the documented engine behaviour holds both in-process and through the
  running staging server (``/api/calculate``).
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
UNIT_TEST_FILE = os.path.join(PROJECT_ROOT, "tests", "test_calculator.py")
CALCULATOR_FILE = os.path.join(PROJECT_ROOT, "calculator.py")
BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")

INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _string_constants(source):
    tree = ast.parse(source)
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _test_names(source):
    tree = ast.parse(source)
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]


# --------------------------------------------------------------------------
# Criterion 1: every 'Safe calculation engine' case is covered
# --------------------------------------------------------------------------

def test_unit_test_file_exists_and_has_tests():
    assert os.path.isfile(UNIT_TEST_FILE), "tests/test_calculator.py is missing"
    names = _test_names(_read(UNIT_TEST_FILE))
    assert len(names) >= 10, names


@pytest.mark.parametrize(
    "topic, keyword",
    [
        ("operators", "operator"),
        ("precedence", "precedence"),
        ("decimals", "decimal"),
        ("percentage", "percent"),
        ("unary minus", "unary"),
        ("formatting", "format"),
        ("division by zero", "division_by_zero"),
        ("invalid inputs", "invalid"),
        ("length limit", "length"),
    ],
)
def test_unit_tests_exist_for_each_topic(topic, keyword):
    names = _test_names(_read(UNIT_TEST_FILE))
    assert any(keyword in name for name in names), (
        f"no test for {topic!r} in tests/test_calculator.py: {names}"
    )


# Every example given in PRD FR1 must literally appear as a test input.
PRD_EXAMPLE_INPUTS = [
    "50%",        # percent
    "200*10%",    # percent inside a product
    "-5+3",       # leading unary minus
    "5*-2",       # unary minus after operator
    "4/2",        # whole number formatting
    "0.1+0.2",    # float noise rounded away
    "1.2.3",      # malformed number
    "5+",         # dangling operator
    "5*/2",       # doubled operators
    "",           # empty input
]


@pytest.mark.parametrize("example", PRD_EXAMPLE_INPUTS)
def test_prd_examples_appear_in_unit_tests(example):
    constants = _string_constants(_read(UNIT_TEST_FILE))
    assert example in constants, f"PRD example {example!r} not used in unit tests"


def test_unit_tests_cover_ui_symbols_leading_dot_and_messages():
    source = _read(UNIT_TEST_FILE)
    constants = _string_constants(source)
    assert any("×" in c for c in constants), "× symbol not tested"
    assert any("÷" in c for c in constants), "÷ symbol not tested"
    assert any(c.startswith(".") and len(c) > 1 for c in constants), "leading '.' not tested"
    assert "Cannot divide by zero" in source
    assert "Invalid expression" in source
    assert "MAX_LENGTH" in source
    assert any(c in constants for c in ("abc", "2^3")), "invalid characters not tested"


# --- mutation checks: the suite must catch each broken PRD rule ----------

def _run_unit_tests_against(tmp_path, calculator_source):
    project = tmp_path / "proj"
    (project / "tests").mkdir(parents=True)
    (project / "calculator.py").write_text(calculator_source, encoding="utf-8")
    shutil.copyfile(UNIT_TEST_FILE, project / "tests" / "test_calculator.py")
    ini = project / "pytest.ini"
    ini.write_text("[pytest]\n", encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(project)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", "-x",
            "-p", "no:cacheprovider", "-c", str(ini),
            "--rootdir", str(project),
            str(project / "tests" / "test_calculator.py"),
        ],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return proc


def _mutate(old, new):
    source = _read(CALCULATOR_FILE)
    assert old in source, f"mutation target not found in calculator.py: {old!r}"
    return source.replace(old, new, 1)


def test_unit_tests_pass_against_unmodified_copy(tmp_path):
    proc = _run_unit_tests_against(tmp_path, _read(CALCULATOR_FILE))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "passed" in proc.stdout


MUTANTS = {
    # Operators: × no longer multiplies.
    "ui_times_symbol": ('"×": "*"', '"×": "+"'),
    # Operators: ÷ no longer divides.
    "ui_divide_symbol": ('"÷": "/"', '"÷": "-"'),
    # Precedence: * and / no longer bind tighter than + and -.
    "precedence": (
        "            right = self.unary()\n            if op == \"*\":",
        "            right = self.expr()\n            if op == \"*\":",
    ),
    # Left-to-right evaluation of + and -.
    "left_assoc_add_sub": ("            right = self.term()\n", "            right = self.expr()\n"),
    # Left-to-right evaluation of * and /.
    "left_assoc_mul_div": (
        "            right = self.unary()\n            if op == \"*\":",
        "            right = self.term()\n            if op == \"*\":",
    ),
    # Percent divides by 100.
    "percent": ("number = number / 100", "number = number / 10"),
    # Unary minus negates.
    "unary_minus": ("return -self.unary()", "return self.unary()"),
    # Numbers may start with a decimal point.
    "leading_dot": ('literal == "."', 'literal.startswith(".")'),
    # Whole numbers have no trailing '.'.
    "strip_trailing_dot": ('text = text.rstrip("0").rstrip(".")', 'text = text.rstrip("0")'),
    # Trailing zeros are stripped.
    "strip_trailing_zeros": ('text = text.rstrip("0").rstrip(".")', "text = text"),
    # Max 10 decimal places.
    "ten_decimal_places": ("DECIMAL_PLACES = 10", "DECIMAL_PLACES = 12"),
    # Division by zero message.
    "div_zero_message": ("raise CalculationError(DIV_ZERO)", "raise CalculationError(INVALID)"),
    # Division by zero detection.
    "div_zero_detection": (
        "if right == 0:\n                    raise CalculationError(DIV_ZERO)",
        "if right == 0:\n                    return Decimal(0)",
    ),
    # Empty input is invalid.
    "empty_input": (
        "if not tokens:\n                raise CalculationError(INVALID)",
        "if not tokens:\n                return \"0\"",
    ),
    # Invalid characters are rejected (mutant silently skips them).
    "invalid_characters": (
        "        raise CalculationError(INVALID)\n    return tokens",
        "        i += 1\n    return tokens",
    ),
    # Malformed number 1.2.3 is invalid (mutant keeps the first part).
    "malformed_number": (
        "            if literal.count(\".\") > 1 or literal == \".\":\n"
        "                raise CalculationError(INVALID)",
        "            if literal.count(\".\") > 1:\n"
        "                literal = \".\".join(literal.split(\".\")[:2])\n"
        "            if literal == \".\":\n"
        "                raise CalculationError(INVALID)",
    ),
    # Dangling operator is invalid (mutant treats end of input as 0).
    "dangling_operator": (
        "if token is None:\n            raise CalculationError(INVALID)",
        "if token is None:\n            return (_NUMBER, Decimal(0))",
    ),
    # Doubled operators are invalid (mutant treats operator as 1).
    "doubled_operators": (
        "if kind != _NUMBER:\n            raise CalculationError(INVALID)",
        "if kind != _NUMBER:\n            return Decimal(1)",
    ),
    # Length limit: more than 100 characters rejected.
    "length_limit_too_loose": (
        "if len(expression) > MAX_LENGTH:", "if len(expression) > MAX_LENGTH + 1:"
    ),
    # Length limit: exactly 100 characters accepted.
    "length_limit_too_strict": (
        "if len(expression) > MAX_LENGTH:", "if len(expression) >= MAX_LENGTH:"
    ),
}


@pytest.mark.parametrize("mutant", sorted(MUTANTS))
def test_unit_tests_detect_broken_engine(tmp_path, mutant):
    old, new = MUTANTS[mutant]
    proc = _run_unit_tests_against(tmp_path, _mutate(old, new))
    assert proc.returncode != 0, (
        f"tests/test_calculator.py did not detect mutant {mutant!r}\n{proc.stdout}"
    )
    assert "failed" in proc.stdout or "error" in proc.stdout.lower()


# --------------------------------------------------------------------------
# Criterion 2: pytest passes
# --------------------------------------------------------------------------

def test_unit_test_file_passes_with_pytest():
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         os.path.join("tests", "test_calculator.py")],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    assert " passed" in proc.stdout
    assert "failed" not in proc.stdout
    assert "error" not in proc.stdout.lower().replace("calculationerror", "")


# --- independent behaviour check of the engine and the running app ------

ENGINE_OK = [
    ("2+3", "5"), ("9-4", "5"), ("6*7", "42"), ("6×7", "42"), ("8/2", "4"), ("8÷2", "4"),
    ("2+3*4", "14"), ("10-4-3", "3"), ("100/10/2", "5"),
    ("50%", "0.5"), ("200*10%", "20"),
    ("-5+3", "-2"), ("5*-2", "-10"),
    (".5+.5", "1"), ("4/2", "2"), ("0.1+0.2", "0.3"), ("1/3", "0.3333333333"),
]
ENGINE_ERR = [
    ("8/0", DIV_ZERO), ("8÷0", DIV_ZERO),
    ("", INVALID), ("abc", INVALID), ("1.2.3", INVALID), ("5+", INVALID),
    ("5*/2", INVALID), ("1" * 101, INVALID),
]


@pytest.mark.parametrize("expression, expected", ENGINE_OK)
def test_engine_results(expression, expected):
    from calculator import evaluate
    assert evaluate(expression) == expected


@pytest.mark.parametrize("expression, message", ENGINE_ERR)
def test_engine_errors(expression, message):
    from calculator import CalculationError, evaluate
    with pytest.raises(CalculationError) as info:
        evaluate(expression)
    assert str(info.value) == message


def _staging_available():
    try:
        import requests
        return requests.get(BASE_URL + "/health", timeout=5).status_code == 200
    except Exception:
        return False


@pytest.mark.e2e
def test_staging_api_matches_engine_rules():
    import requests
    if not _staging_available():
        pytest.fail(f"staging server not reachable at {BASE_URL}")
    for expression, expected in ENGINE_OK:
        resp = requests.post(BASE_URL + "/api/calculate", json={"expression": expression}, timeout=10)
        assert resp.status_code == 200, (expression, resp.text)
        assert resp.json()["result"] == expected, expression
    for expression, message in ENGINE_ERR:
        resp = requests.post(BASE_URL + "/api/calculate", json={"expression": expression}, timeout=10)
        assert resp.status_code == 400, (expression, resp.text)
        assert resp.json() == {"error": message}, expression
    # Successful results persist and can be read back.
    history = requests.get(BASE_URL + "/api/history", timeout=10).json()
    assert any(item["expression"] == "0.1+0.2" and item["result"] == "0.3" for item in history)
