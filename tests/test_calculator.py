"""Unit tests for the safe expression evaluator (calculator.py)."""
from __future__ import annotations

import ast
import decimal
import os
from decimal import Decimal

import pytest

import calculator
from calculator import DIV_ZERO, INVALID, MAX_LENGTH, CalculationError, evaluate, format_result

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALCULATOR_PATH = os.path.join(PROJECT_ROOT, "calculator.py")


def _ok(cases):
    return pytest.mark.parametrize("expression, expected", cases)


# --- operators -----------------------------------------------------------

@_ok([
    ("2+3", "5"),
    ("9-4", "5"),
    ("6×7", "42"),
    ("6*7", "42"),
    ("8÷2", "4"),
    ("8/2", "4"),
])
def test_operators(expression, expected):
    assert evaluate(expression) == expected


@_ok([
    ("6×2*3÷4/1", "9"),
    ("2*3×4", "24"),
    ("8÷2/2", "2"),
    ("1+2-3×4÷2", "-3"),
])
def test_mixed_ascii_and_ui_operator_symbols(expression, expected):
    assert evaluate(expression) == expected


# --- precedence and associativity ----------------------------------------

@_ok([
    ("2+3*4", "14"),
    ("10-4-3", "3"),
    ("100/10/2", "5"),
    ("2*3+4*5", "26"),
    ("12×3+4", "40"),
    ("2-3*4", "-10"),
    ("20/4*5", "25"),
])
def test_precedence_and_left_associativity(expression, expected):
    assert evaluate(expression) == expected


# --- decimals ------------------------------------------------------------

@_ok([
    ("7.5-2.5", "5"),
    (".5+.5", "1"),
    ("5.+1", "6"),
    ("0.1+0.2", "0.3"),
    ("1.25*4", "5"),
    ("3.14", "3.14"),
])
def test_decimals(expression, expected):
    assert evaluate(expression) == expected


# --- percent -------------------------------------------------------------

@_ok([
    ("50%", "0.5"),
    ("200*10%", "20"),
    ("100+10%", "100.1"),
    ("-5%", "-0.05"),
    ("50÷100%", "50"),
])
def test_percent(expression, expected):
    assert evaluate(expression) == expected


# --- unary minus ---------------------------------------------------------

@_ok([
    ("-5+3", "-2"),
    ("5*-2", "-10"),
    ("5--2", "7"),
    ("--5", "5"),
    ("8/-2", "-4"),
])
def test_unary_minus(expression, expected):
    assert evaluate(expression) == expected


# --- formatting ----------------------------------------------------------

@_ok([
    ("4/2", "2"),
    ("1/3", "0.3333333333"),
    ("2/3", "0.6666666667"),
    ("-0*5", "0"),
    ("0.00000000001", "0"),
    ("-0.00000000001", "0"),
    (" 2 + 2 ", "4"),
    ("1000000*1000000", "1000000000000"),
])
def test_result_formatting(expression, expected):
    result = evaluate(expression)
    assert isinstance(result, str)
    assert result == expected


@pytest.mark.parametrize("value, expected", [
    (Decimal("2.50"), "2.5"),
    (Decimal("1E+3"), "1000"),
    (Decimal("-0"), "0"),
    (Decimal("0.12345678905"), "0.1234567891"),
    (Decimal("7"), "7"),
])
def test_format_result(value, expected):
    assert format_result(value) == expected


@_ok([
    ("2.5*2", "5"),
    ("0.5+0.5", "1"),
    ("1/8", "0.125"),
    ("0.1*0.1", "0.01"),
    ("0.001*0.001", "0.000001"),
    ("7.10+0", "7.1"),
])
def test_result_formatting_strips_trailing_zeros_without_exponent(expression, expected):
    result = evaluate(expression)
    assert result == expected
    assert "e" not in result.lower()


@pytest.mark.parametrize("expression", [
    "1/3", "2/3", "1/7", "10/3", "-1/3", "22÷7", "0.12345678912345", "1/8",
])
def test_results_have_at_most_ten_decimal_places(expression):
    result = evaluate(expression)
    assert "e" not in result.lower()
    if "." in result:
        assert len(result.split(".", 1)[1]) <= 10
        assert not result.endswith("0")


def test_format_result_large_number_has_no_exponent():
    result = format_result(Decimal("1E+40"))
    assert result == "1" + "0" * 40
    assert "E" not in result


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), 1.5, "2"])
def test_format_result_rejects_non_finite_or_non_decimal(value):
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        format_result(value)


# --- division by zero ----------------------------------------------------

@pytest.mark.parametrize("expression", ["8/0", "8÷0", "1/0.0", "8/0%", "5+3/0", "0/0"])
def test_division_by_zero(expression):
    with pytest.raises(CalculationError, match="^Cannot divide by zero$"):
        evaluate(expression)


@pytest.mark.parametrize("expression", ["2+3×4÷0", "2+3*4/0", "1+2÷0", "5×0÷0", "6÷2÷0"])
def test_division_by_zero_inside_precedence_chain(expression):
    with pytest.raises(CalculationError, match="^Cannot divide by zero$"):
        evaluate(expression)


@_ok([
    ("0÷5", "0"),
    ("0/5", "0"),
    ("-0÷5", "0"),
    ("0÷0.5", "0"),
])
def test_zero_divided_by_non_zero_is_zero(expression, expected):
    assert evaluate(expression) == expected


# --- invalid input -------------------------------------------------------

@pytest.mark.parametrize("expression", [
    "",
    "   ",
    "5+",
    "5*/2",
    "*5",
    "%",
    "1.2.3",
    ".",
    "abc",
    "2^3",
    "1e3",
    "5%%",
    "+5",
    "5*+2",
    "5 5",
    "5/(0)",
    "(1+2)",
    "5\t+1",
    "²+1",
    "٣+1",
    "5-",
    "-",
    "1" * (MAX_LENGTH + 1),
    "5×÷2",
    "5÷×2",
    "5++2",
    "5×%",
    "5-*2",
    "5÷",
    "×5",
    "5%2",
])
def test_invalid_expressions(expression):
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        evaluate(expression)


@pytest.mark.parametrize("value", [None, 5, True, [], b"2+3"])
def test_non_string_input_is_invalid(value):
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        evaluate(value)


# --- length limit --------------------------------------------------------

def test_expression_of_exactly_max_length_is_accepted():
    expression = "1+" * 49 + "01"
    assert len(expression) == MAX_LENGTH
    assert evaluate(expression) == "50"


def test_expression_one_over_max_length_is_rejected():
    expression = "1+" * 49 + "001"
    assert len(expression) == MAX_LENGTH + 1
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        evaluate(expression)


def test_length_limit_counts_characters_not_bytes():
    expression = "1" + "×1" * 49 + "1"
    assert len(expression) == MAX_LENGTH
    assert len(expression.encode("utf-8")) > MAX_LENGTH
    assert evaluate(expression) == "11"


def test_multibyte_expression_one_over_max_length_is_rejected():
    expression = "1" + "×1" * 49 + "11"
    assert len(expression) == MAX_LENGTH + 1
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        evaluate(expression)


def test_long_padding_with_spaces_counts_towards_limit():
    with pytest.raises(CalculationError, match="^Invalid expression$"):
        evaluate("2+2" + " " * MAX_LENGTH)


# --- error type and constants --------------------------------------------

def test_constants():
    assert MAX_LENGTH == 100
    assert INVALID == "Invalid expression"
    assert DIV_ZERO == "Cannot divide by zero"


def test_calculation_error_is_value_error_with_exact_message():
    assert issubclass(CalculationError, ValueError)
    with pytest.raises(CalculationError) as invalid:
        evaluate("5+")
    assert str(invalid.value) == INVALID
    with pytest.raises(CalculationError) as div_zero:
        evaluate("8/0")
    assert str(div_zero.value) == DIV_ZERO


# --- robustness ----------------------------------------------------------

def test_many_unary_minuses_do_not_recurse_too_deep():
    expression = "-" * 99 + "5"
    assert len(expression) == MAX_LENGTH
    assert evaluate(expression) == "-5"


def test_huge_numbers_do_not_crash():
    expression = "9" * 49 + "*" + "9" * 50
    assert len(expression) == MAX_LENGTH
    result = evaluate(expression)
    assert isinstance(result, str)
    assert "E" not in result


def test_global_decimal_context_is_unchanged():
    before = decimal.getcontext().prec
    evaluate("1/3")
    with pytest.raises(CalculationError):
        evaluate("8/0")
    assert decimal.getcontext().prec == before


# --- static checks -------------------------------------------------------

def _source():
    with open(CALCULATOR_PATH, encoding="utf-8") as handle:
        return handle.read()


def test_calculator_source_has_no_eval_or_exec_text():
    source = _source()
    assert ("ev" + "al(") not in source
    assert ("ex" + "ec(") not in source


def test_calculator_source_has_no_dangerous_calls():
    tree = ast.parse(_source())
    forbidden = {"ev" + "al", "ex" + "ec", "comp" + "ile", "literal_" + "ev" + "al"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                assert func.id not in forbidden
            elif isinstance(func, ast.Attribute):
                assert func.attr not in forbidden


def test_calculator_does_not_import_flask_or_sqlite():
    tree = ast.parse(_source())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "flask" not in imported
    assert "sqlite3" not in imported
    assert calculator.__name__ == "calculator"
