"""Static checks for static/script.js (served through the Flask test client)."""
from __future__ import annotations

import os

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_PATH = os.path.join(PROJECT_ROOT, "static", "script.js")

# Built from pieces so this file itself never contains the forbidden text.
FORBIDDEN_CALLS = ("ev" + "al(", "ex" + "ec(", "." + "ex" + "ec(", "new " + "Function")
UNSAFE_DOM = ("inner" + "HTML", "outer" + "HTML", "insertAdjacent" + "HTML", "document." + "write")


@pytest.fixture
def script_text(client):
    response = client.get("/static/script.js")
    assert response.status_code == 200
    try:
        return response.get_data(as_text=True)
    finally:
        response.close()


def test_script_is_served_and_strict(script_text):
    assert script_text.lstrip().startswith("'use strict';")


def test_script_wires_buttons_api_and_keyboard(script_text):
    assert "/api/calculate" in script_text
    assert "textContent" in script_text
    assert "dataset" in script_text or "data-action" in script_text
    assert "keydown" in script_text
    assert "application/json" in script_text
    assert "calculator:calculated" in script_text


def test_script_handles_all_keypad_actions(script_text):
    for action in ("'clear'", "'delete'", "'equals'"):
        assert action in script_text
    assert "MAX_LENGTH = 100" in script_text


@pytest.mark.parametrize("needle", UNSAFE_DOM)
def test_script_has_no_unsafe_dom_writes(script_text, needle):
    assert needle not in script_text


@pytest.mark.parametrize("needle", FORBIDDEN_CALLS)
def test_script_never_runs_code_from_strings(needle):
    with open(SCRIPT_PATH, encoding="utf-8") as handle:
        source = handle.read()
    assert needle not in source


def test_script_sends_no_credentials_or_cors(script_text):
    assert "credentials" not in script_text
    assert "mode:" not in script_text


def test_index_still_loads_script(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "script.js" in response.get_data(as_text=True)
