"""Static checks for the history panel code in static/script.js (task #44, REQ-005)."""
from __future__ import annotations

import os
import re

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(PROJECT_ROOT, "static", "script.js")

# Built from pieces so this file itself never contains the forbidden text.
UNSAFE_DOM = ("inner" + "HTML", "outer" + "HTML", "insertAdjacent" + "HTML", "document." + "write")
FORBIDDEN = ("con" + "firm(", "console." + "error", "Reg" + "Exp", "ev" + "al", "ex" + "ec")


@pytest.fixture
def script_text(client):
    response = client.get("/static/script.js")
    assert response.status_code == 200
    try:
        return response.get_data(as_text=True)
    finally:
        response.close()


def test_script_still_strict(script_text):
    assert script_text.lstrip().startswith("'use strict';")


@pytest.mark.parametrize(
    "needle",
    [
        "/api/history",
        "'DELETE'",
        "'history-list'",
        "'history-empty'",
        "'clear-history'",
        "createElement('li')",
        "textContent",
        "HISTORY_LIMIT = 50",
        "insertBefore",
    ],
)
def test_history_code_present(script_text, needle):
    assert needle in script_text


def test_listens_for_calculated_event(script_text):
    assert re.search(r"addEventListener\(\s*'calculator:calculated'", script_text)


def test_clear_button_has_click_listener(script_text):
    assert re.search(r"clearButton\.addEventListener\(\s*'click'", script_text)


@pytest.mark.parametrize("needle", UNSAFE_DOM)
def test_no_unsafe_dom_writes(script_text, needle):
    assert needle not in script_text


@pytest.mark.parametrize("needle", FORBIDDEN)
def test_no_forbidden_text(needle):
    with open(SCRIPT_PATH, encoding="utf-8") as handle:
        source = handle.read()
    # Matches the needle at the start of a word, comments included.
    assert re.search(r"(?<!\w)" + re.escape(needle), source) is None


def test_history_requests_are_same_origin_without_options(script_text):
    assert "credentials" not in script_text
    assert "mode:" not in script_text


def test_history_block_is_separate_from_calculator_block(script_text):
    # The calculator block still ends before the history block starts.
    calc_end = script_text.find("})();")
    history_start = script_text.find("getElementById('history-list')")
    assert 0 < calc_end < history_start
