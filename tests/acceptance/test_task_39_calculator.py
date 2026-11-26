"""Acceptance tests for task #39 / REQ-001: safe calculation engine (calculator.py).

These tests exercise the real ``calculator.evaluate`` public API exactly as the
rest of the application will use it, plus static checks of the source tree.
"""
from __future__ import annotations

import ast
import builtins
import os
import re

import pytest

import calculator
from calculator import CalculationError, evaluate

pytestmark = pytest.mark.acceptance

PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"

# Built dynamically so this file itself never contains the forbidden text.
FORBIDDEN_NAMES = ("ev" + "al", "ex" + "ec")
FORBIDDEN_TEXT = tuple(name + "(" for name in FORBIDDEN_NAMES)
SKIP_DIRS = {"venv", ".venv", "env", ".git", "__pycache__", "node_modules", ".pytest_cache"}


def _ok(expr, expected):
    result = evaluate(expr)
    assert isinstance(result, str), f"{expr!r} returned non-str {result!r}"
    assert result == expected, f"{expr!r} -> {result!r}, expected {expected!r}"


def _err(expr, message):
    with pytest.raises(CalculationError) as info:
        evaluate(expr)
    assert str(info.value) == message, f"{expr!r} -> {str(info.value)!r}"


# ------------------------------------------------------------------ basic operations
@pytest.mark.parametrize(
    "expr,expected",
    [
        ("2+3", "5"),
        ("10-4", "6"),
        ("6*7", "42"),
        ("8/2", "4"),
        ("7-10", "-3"),
        ("1.5+2.25", "3.75"),
        ("0.5*4", "2"),
        ("12", "12"),
    ],
)
def test_basic_operations(expr, expected):
    _ok(expr, expected)


@pytest.mark.parametrize(
    "expr,expected",
    [("6×7", "42"), ("8÷2", "4"), ("3×4÷2", "6"), ("2+3×4", "14"), ("9÷3-1", "2")],
)
def test_ui_symbols_times_and_divide(expr, expected):
    _ok(expr, expected)


def test_ui_symbols_equal_ascii_operators():
    assert evaluate("12×3÷4") == evaluate("12*3/4") == "9"


# ------------------------------------------------------------------ precedence / associativity
@pytest.mark.parametrize(
    "expr,expected",
    [
        ("2+3*4", "14"),
        ("2*3+4", "10"),
        ("10-6/2", "7"),
        ("1+2*3-4/2", "5"),
        ("10-2-3", "5"),
        ("100/10/2", "5"),
        ("2*3/4", "1.5"),
        ("8/4*2", "4"),
        ("10-5+2", "7"),
    ],
)
def test_precedence_and_left_to_right(expr, expected):
    _ok(expr, expected)


# ------------------------------------------------------------------ percent
@pytest.mark.parametrize(
    "expr,expected",
    [("50%", "0.5"), ("200*10%", "20"), ("100%", "1"), ("5%", "0.05"), ("50%+1", "1.5"), ("12.5%", "0.125")],
)
def test_postfix_percent(expr, expected):
    _ok(expr, expected)


# ------------------------------------------------------------------ unary minus
@pytest.mark.parametrize(
    "expr,expected",
    [("-5+3", "-2"), ("5*-2", "-10"), ("-5", "-5"), ("10/-4", "-2.5"), ("2--3", "5"), ("-2*-3", "6"), ("-50%", "-0.5")],
)
def test_unary_minus(expr, expected):
    _ok(expr, expected)


# ------------------------------------------------------------------ decimals
@pytest.mark.parametrize("expr,expected", [(".5", "0.5"), (".5+.25", "0.75"), ("0.25*4", "1"), ("3.14", "3.14")])
def test_decimal_numbers(expr, expected):
    _ok(expr, expected)


def test_spaces_are_allowed():
    _ok(" 2 + 3 * 4 ", "14")
    _ok("6 × 7", "42")


# ------------------------------------------------------------------ result formatting
@pytest.mark.parametrize(
    "expr,expected",
    [
        ("4/2", "2"),
        ("0.1+0.2", "0.3"),
        ("1/3", "0.3333333333"),
        ("2/3", "0.6666666667"),
        ("10/4", "2.5"),
        ("1.50+1", "2.5"),
        ("5.0", "5"),
        ("2.5*2", "5"),
        ("0.1*3", "0.3"),
        ("1-1", "0"),
        ("-0", "0"),
    ],
)
def test_result_formatting(expr, expected):
    _ok(expr, expected)


def test_result_has_at_most_ten_decimals_and_no_exponent():
    for expr in ("1/7", "22/7", "1/3", "0.0000000001*1", "123456789*987654321", "1/0.0001"):
        result = evaluate(expr)
        assert "e" not in result.lower(), result
        if "." in result:
            decimals = result.split(".")[1]
            assert len(decimals) <= 10, result
            assert not decimals.endswith("0"), result
            assert not result.endswith(".0"), result


def test_large_whole_number_formatting():
    _ok("123456789*987654321", "121932631112635269")
    _ok("1/0.0001", "10000")


# ------------------------------------------------------------------ errors
@pytest.mark.parametrize("expr", ["8/0", "8÷0", "5/0.0", "1/(0)".replace("(", "").replace(")", ""), "3+4/0", "8/-0", "1/0%"])
def test_division_by_zero(expr):
    _err(expr, DIV_ZERO)


@pytest.mark.parametrize(
    "expr",
    [
        "",
        "   ",
        "1.2.3",
        "5+",
        "5*/2",
        "*5",
        "/5",
        "2**3",
        "5 5",
        "abc",
        "2+a",
        "(1+2)",
        "__import__('os')",
        "1;2",
        "2^3",
        ".",
        "%",
        "50%%",
        "1e5",
        "٣+1",
        "5++",
    ],
)
def test_invalid_expressions(expr):
    _err(expr, INVALID)


@pytest.mark.parametrize("value", [None, 5, 3.0, b"2+2", ["2+2"]])
def test_non_string_input_is_invalid(value):
    with pytest.raises(CalculationError) as info:
        evaluate(value)
    assert str(info.value) == INVALID


def test_length_limit_100_characters():
    exactly_100 = "1+" * 49 + "10"
    assert len(exactly_100) == 100
    _ok(exactly_100, "59")
    too_long = exactly_100 + "0"
    assert len(too_long) == 101
    _err(too_long, INVALID)
    _err("1" * 101, INVALID)
    _err(" " * 101, INVALID)


def test_calculation_error_is_exception_with_clean_message():
    assert issubclass(CalculationError, Exception)
    try:
        evaluate("8/0")
    except CalculationError as exc:
        assert exc.args == (DIV_ZERO,) or str(exc) == DIV_ZERO
    else:  # pragma: no cover
        pytest.fail("no error raised")


def test_errors_do_not_leak_other_exception_types():
    weird = ["1" * 100, "9" * 50 + "*" + "9" * 49, "0.0000000001/9999999999", "-" * 100 + "1"[:0], "--5", "-" * 99 + "5"]
    for expr in weird:
        try:
            result = evaluate(expr)
        except CalculationError as exc:
            assert str(exc) in (INVALID, DIV_ZERO)
        else:
            assert isinstance(result, str)


# ------------------------------------------------------------------ safety: no dynamic code execution
def test_evaluate_never_calls_builtin_eval_or_exec(monkeypatch):
    calls = []

    def trap(name):
        def _trap(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"{name} was called")
        return _trap

    for name in FORBIDDEN_NAMES + ("compile",):
        monkeypatch.setattr(builtins, name, trap(name))
    assert evaluate("2+3×4") == "14"
    assert evaluate("200*10%") == "20"
    with pytest.raises(CalculationError):
        evaluate("8÷0")
    with pytest.raises(CalculationError):
        evaluate("__import__('os').system('echo hi')")
    assert calls == []


def test_calculator_ast_has_no_dynamic_execution():
    path = os.path.join(PROJECT_ROOT, "calculator.py")
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    banned = set(FORBIDDEN_NAMES) | {"compile", "__import__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            assert name not in banned, f"calculator.py calls {name} at line {node.lineno}"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
            for m in mods:
                assert m.split(".")[0] not in {"ast", "subprocess", "os", "importlib"}, m


def _project_source_files():
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            if name.endswith((".py", ".js", ".html")):
                yield os.path.join(root, name)


def test_no_eval_or_exec_text_anywhere_in_code():
    files = list(_project_source_files())
    assert any(f.endswith("calculator.py") for f in files)
    assert any(f.endswith("app.py") for f in files)
    offenders = []
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                for text in FORBIDDEN_TEXT:
                    # Word boundary so identifiers like ``no_eval_or_exec(`` are not hits.
                    if re.search(r"(?<!\w)" + re.escape(text), line):
                        rel = os.path.relpath(path, PROJECT_ROOT)
                        # Existing static-check tests assert the text is absent; allow
                        # only string literals inside `assert ... not in` checks.
                        if rel.startswith("tests") and "not in" in line and "assert" in line:
                            continue
                        offenders.append(f"{rel}:{lineno}: {line.strip()}")
    assert offenders == [], "\n".join(offenders)


def test_module_exposes_documented_api():
    assert callable(calculator.evaluate)
    assert getattr(calculator, "MAX_LENGTH", 100) == 100
