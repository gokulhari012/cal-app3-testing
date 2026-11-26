"""Additional regression / edge-case tests for calculator.py (task #39)."""
from __future__ import annotations

import os
import re

import pytest

from calculator import DIV_ZERO, INVALID, MAX_LENGTH, CalculationError, evaluate

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SKIP_DIRS = {"venv", ".venv", "env", ".git", "__pycache__", "node_modules", "tests",
              ".pytest_cache", "test-results", "artifacts"}


# --- PRD acceptance examples (docs/PRD.md, milestone 1) -------------------

@pytest.mark.parametrize("expression, expected", [
    ("2+3*4", "14"),
    ("7.5-2.5", "5"),
    ("50%", "0.5"),
    ("0.1+0.2", "0.3"),
    ("200*10%", "20"),
])
def test_prd_examples(expression, expected):
    assert evaluate(expression) == expected


def test_prd_error_examples():
    with pytest.raises(CalculationError) as div:
        evaluate("8/0")
    assert str(div.value) == DIV_ZERO
    with pytest.raises(CalculationError) as bad:
        evaluate("5+")
    assert str(bad.value) == INVALID


# --- whitelist edge cases -------------------------------------------------

@pytest.mark.parametrize("expression", [
    "5\n+1",
    "5 +1",          # non-breaking space
    "５+1",           # fullwidth digit five
    "1_000+1",
    "1,5+1",
    "2**3",
    "5//2",
    "__import__",
    "1 2",
    "5%3",
    "-%",
    "5×",
    "÷5",
    "x",
])
def test_more_invalid_inputs(expression):
    with pytest.raises(CalculationError) as info:
        evaluate(expression)
    assert str(info.value) == INVALID


@pytest.mark.parametrize("expression, expected", [
    ("5 %", "0.05"),
    ("2 × 3 ÷ 4", "1.5"),
    ("10-2×3", "4"),
    ("-2*-3", "6"),
    ("0.5×0.5", "0.25"),
    ("007+1", "8"),
    ("1-1", "0"),
    ("-0", "0"),
    ("0", "0"),
])
def test_more_valid_inputs(expression, expected):
    assert evaluate(expression) == expected


# --- rounding --------------------------------------------------------------

@pytest.mark.parametrize("expression, expected", [
    ("0.00000000005", "0.0000000001"),   # half-up at the 10th place
    ("0.00000000004", "0"),
    ("1.12345678904", "1.123456789"),     # trailing zero stripped after rounding
    ("10/4", "2.5"),
    ("-1/3", "-0.3333333333"),
])
def test_rounding_to_ten_places(expression, expected):
    assert evaluate(expression) == expected


def test_result_never_ends_with_dot_or_trailing_zero():
    for expression in ["2.50*1", "5.", "3.10", "1.0000000000"]:
        result = evaluate(expression)
        assert not result.endswith(".")
        if "." in result:
            assert not result.endswith("0")


# --- division by zero beats other errors? only for valid syntax -----------

def test_division_by_zero_with_negative_zero_and_percent_zero():
    for expression in ["5/-0", "5/0.000", "5÷0%"]:
        with pytest.raises(CalculationError) as info:
            evaluate(expression)
        assert str(info.value) == DIV_ZERO


# --- exceptions do not leak internals --------------------------------------

@pytest.mark.parametrize("expression", [
    "9" * 50 + "/" + "0." + "0" * 46 + "1",   # very large quotient
    "-" * MAX_LENGTH,
    "%" * MAX_LENGTH,
    "." * MAX_LENGTH,
])
def test_only_calculation_error_escapes(expression):
    assert len(expression) <= MAX_LENGTH
    try:
        result = evaluate(expression)
    except CalculationError as exc:
        assert str(exc) in (INVALID, DIV_ZERO)
        assert exc.__cause__ is None
    else:
        assert isinstance(result, str)
        assert "E" not in result and "e" not in result


def test_exactly_max_length_with_spaces_accepted():
    expression = " " * (MAX_LENGTH - 3) + "2+2"
    assert len(expression) == MAX_LENGTH
    assert evaluate(expression) == "4"


# --- acceptance criterion 2: no eval/exec anywhere in the code -------------

def _source_files():
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for name in files:
            if name.endswith((".py", ".js", ".html")):
                yield os.path.join(root, name)


def test_no_eval_or_exec_call_anywhere_in_application_code():
    pattern = re.compile(r"\b(" + "ev" + "al" + "|" + "ex" + "ec" + r")\s*\(")
    offenders = []
    files = list(_source_files())
    assert any(f.endswith("calculator.py") for f in files)
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for lineno, line in enumerate(handle, 1):
                if pattern.search(line):
                    offenders.append(f"{os.path.relpath(path, PROJECT_ROOT)}:{lineno}")
    assert offenders == []
