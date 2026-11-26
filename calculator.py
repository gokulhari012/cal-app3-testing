"""Safe arithmetic expression evaluator for the Student Calculator.

The evaluator never hands user input to Python's eval/exec. Instead it:

1. checks the raw input length (at most ``MAX_LENGTH`` characters),
2. splits the text into tokens using a strict character whitelist
   (ASCII digits, ``.``, ``+ - * / × ÷ %`` and spaces), and
3. evaluates the tokens with a small recursive-descent parser using
   :class:`decimal.Decimal` arithmetic.

Grammar (``*`` and ``/`` bind tighter than ``+`` and ``-``; equal
precedence is evaluated left to right)::

    expr    := term (("+" | "-") term)*
    term    := unary (("*" | "/") unary)*
    unary   := "-" unary | postfix
    postfix := NUMBER ["%"]

Every failure is reported as :class:`CalculationError` carrying one of two
fixed, user-facing messages: ``"Cannot divide by zero"`` or
``"Invalid expression"``.
"""
from __future__ import annotations

import decimal
import logging
from decimal import Decimal
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_LENGTH = 100
INVALID = "Invalid expression"
DIV_ZERO = "Cannot divide by zero"

#: Number of decimal places kept in a formatted result.
DECIMAL_PLACES = 10

_PRECISION = 28
_DIGITS = frozenset("0123456789")
_OPERATORS = {
    "+": "+",
    "-": "-",
    "*": "*",
    "/": "/",
    "×": "*",  # ×
    "÷": "/",  # ÷
    "%": "%",
}

_NUMBER = "NUMBER"
_OP = "OP"

Token = Tuple[str, object]


class CalculationError(ValueError):
    """Raised when an expression cannot be evaluated.

    ``str(error)`` is always either :data:`INVALID` or :data:`DIV_ZERO`, so
    it is safe to show to the user.
    """


def _tokenize(text: str) -> List[Token]:
    """Split ``text`` into ``(kind, value)`` tokens using a whitelist."""
    tokens: List[Token] = []
    i = 0
    length = len(text)
    while i < length:
        char = text[i]
        if char == " ":
            i += 1
            continue
        if char in _DIGITS or char == ".":
            start = i
            while i < length and (text[i] in _DIGITS or text[i] == "."):
                i += 1
            literal = text[start:i]
            if literal.count(".") > 1 or literal == ".":
                raise CalculationError(INVALID)
            tokens.append((_NUMBER, Decimal(literal)))
            continue
        if char in _OPERATORS:
            tokens.append((_OP, _OPERATORS[char]))
            i += 1
            continue
        raise CalculationError(INVALID)
    return tokens


class _Parser:
    """Recursive-descent parser that evaluates a token list."""

    def __init__(self, tokens: List[Token]) -> None:
        self.tokens = tokens
        self.index = 0

    def peek(self) -> Optional[Token]:
        if self.index < len(self.tokens):
            return self.tokens[self.index]
        return None

    def advance(self) -> Token:
        token = self.peek()
        if token is None:
            raise CalculationError(INVALID)
        self.index += 1
        return token

    def _peek_op(self, *ops: str) -> Optional[str]:
        token = self.peek()
        if token is not None and token[0] == _OP and token[1] in ops:
            return token[1]  # type: ignore[return-value]
        return None

    def parse(self) -> Decimal:
        value = self.expr()
        if self.peek() is not None:
            raise CalculationError(INVALID)
        return value

    def expr(self) -> Decimal:
        value = self.term()
        while True:
            op = self._peek_op("+", "-")
            if op is None:
                return value
            self.advance()
            right = self.term()
            value = value + right if op == "+" else value - right

    def term(self) -> Decimal:
        value = self.unary()
        while True:
            op = self._peek_op("*", "/")
            if op is None:
                return value
            self.advance()
            right = self.unary()
            if op == "*":
                value = value * right
            else:
                if right == 0:
                    raise CalculationError(DIV_ZERO)
                value = value / right

    def unary(self) -> Decimal:
        if self._peek_op("-") is not None:
            self.advance()
            return -self.unary()
        return self.postfix()

    def postfix(self) -> Decimal:
        kind, value = self.advance()
        if kind != _NUMBER:
            raise CalculationError(INVALID)
        number: Decimal = value  # type: ignore[assignment]
        if self._peek_op("%") is not None:
            self.advance()
            number = number / 100
        return number


def format_result(d: Decimal) -> str:
    """Format a Decimal for display.

    Rounds to :data:`DECIMAL_PLACES` places (half up), never uses exponent
    notation, strips trailing zeros and a trailing ``.``, and turns ``-0``
    into ``0``.
    """
    if not isinstance(d, Decimal) or not d.is_finite():
        raise CalculationError(INVALID)
    try:
        with decimal.localcontext() as ctx:
            # Enough precision to hold every integer digit plus the decimals.
            ctx.prec = max(_PRECISION, d.adjusted() + DECIMAL_PLACES + 2)
            quantized = d.quantize(
                Decimal(1).scaleb(-DECIMAL_PLACES), rounding=decimal.ROUND_HALF_UP
            )
            text = format(quantized, "f")
    except decimal.DecimalException:
        raise CalculationError(INVALID) from None
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def evaluate(expression: object) -> str:
    """Evaluate an arithmetic ``expression`` and return the formatted result.

    Raises :class:`CalculationError` with :data:`DIV_ZERO` for a division by
    zero and :data:`INVALID` for anything else that is not a valid
    expression (wrong type, empty, too long, bad characters, bad syntax).
    """
    if not isinstance(expression, str):
        raise CalculationError(INVALID)
    if len(expression) > MAX_LENGTH:
        logger.debug("Rejected expression longer than %d characters", MAX_LENGTH)
        raise CalculationError(INVALID)
    try:
        with decimal.localcontext() as ctx:
            ctx.prec = _PRECISION
            tokens = _tokenize(expression)
            if not tokens:
                raise CalculationError(INVALID)
            value = _Parser(tokens).parse()
            return format_result(value)
    except CalculationError as exc:
        logger.debug("Calculation rejected: %s", exc)
        raise
    except decimal.DecimalException:
        logger.debug("Calculation rejected by decimal arithmetic")
        raise CalculationError(INVALID) from None
