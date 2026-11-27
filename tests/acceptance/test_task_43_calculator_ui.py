"""Acceptance tests for task #43 / REQ-004: calculator button logic in the browser.

Runs against the staging server (base_url / APP_BASE_URL) with Playwright.
"""
from __future__ import annotations

import json
import os
import random
import urllib.request

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.acceptance]

pytest.importorskip("playwright.sync_api")

ALL_LABELS = ["AC", "DEL", "%", "÷", "×", "-", "+", "=", ".",
              "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"]


@pytest.fixture
def staging_url(base_url):
    url = base_url or os.environ.get("APP_BASE_URL") or "http://127.0.0.1:5055"
    return url.rstrip("/")


def _history(staging_url):
    with urllib.request.urlopen(staging_url + "/api/history", timeout=10) as resp:
        assert resp.status == 200
        return json.loads(resp.read().decode("utf-8"))


def _open(page):
    page.set_viewport_size({"width": 1280, "height": 900})
    resp = page.goto("/")
    assert resp is not None and resp.status == 200
    page.wait_for_load_state("load")


def _press(page, *labels):
    for label in labels:
        # exact text match avoids "0" matching nothing else; labels are unique per key
        page.locator(".keypad button", has_text=label).locator(
            f"xpath=self::*[normalize-space(text())='{label}']").first.click()


def _expr(page):
    return page.locator("#expression").text_content()


def _result(page):
    return page.locator("#result").text_content()


def _wait_result(page, text):
    page.wait_for_function(
        "t => document.getElementById('result').textContent === t", arg=text, timeout=5000)


def _type_digits(page, number):
    for ch in str(number):
        _press(page, ch)


# ---------------------------------------------------------------- layout / display

def test_page_has_19_buttons_and_two_line_display(page):
    _open(page)
    keys = page.locator(".keypad button")
    assert keys.count() == 19
    labels = sorted(k.strip() for k in keys.all_text_contents())
    assert labels == sorted(ALL_LABELS)
    for i in range(19):
        assert keys.nth(i).is_visible()
    expr_box = page.locator("#expression").bounding_box()
    res_box = page.locator("#result").bounding_box()
    assert expr_box and res_box
    assert expr_box["y"] < res_box["y"], "expression line must be above result line"
    assert _expr(page) == ""
    assert _result(page) == "0"


def test_every_input_button_appends_its_symbol(page):
    _open(page)
    _press(page, "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", ".")
    assert _expr(page) == "1234567890."
    _press(page, "AC")
    _press(page, "7", "+", "8", "-", "9", "×", "6", "÷", "3", "%")
    assert _expr(page) == "7+8-9×6÷3%"


def test_ac_clears_expression_and_result(page):
    _open(page)
    _press(page, "9", "+", "1", "=")
    _wait_result(page, "10")
    _press(page, "AC")
    assert _expr(page) == ""
    assert _result(page) == "0"
    # AC also clears an error state
    _press(page, "5", "+", "=")
    _wait_result(page, "Invalid expression")
    _press(page, "AC")
    assert _expr(page) == ""
    assert _result(page) == "0"
    assert "error" not in (page.locator("#result").get_attribute("class") or "")


def test_del_removes_last_character(page):
    _open(page)
    _press(page, "1", "2", "+", "3")
    _press(page, "DEL")
    assert _expr(page) == "12+"
    _press(page, "DEL")
    assert _expr(page) == "12"
    _press(page, "DEL", "DEL")
    assert _expr(page) == ""
    _press(page, "DEL")  # no crash on empty
    assert _expr(page) == ""
    assert _result(page) == "0"


# ---------------------------------------------------------------- = and the API

def test_equals_posts_and_shows_result_and_persists(page, staging_url):
    _open(page)
    a = random.randint(100000, 999999)
    b = random.randint(1000, 9999)
    expected = str(a * 3 + b)
    requests_seen = []
    page.on("request", lambda r: requests_seen.append(r) if "/api/calculate" in r.url else None)
    _type_digits(page, a)
    _press(page, "×", "3", "+")
    _type_digits(page, b)
    _press(page, "=")
    _wait_result(page, expected)
    assert _expr(page) == f"{a}×3+{b}"
    assert "error" not in (page.locator("#result").get_attribute("class") or "")
    assert len(requests_seen) == 1
    req = requests_seen[0]
    assert req.method == "POST"
    assert json.loads(req.post_data) == {"expression": f"{a}×3+{b}"}
    # persisted: visible through the API and still there after a reload
    hist = _history(staging_url)
    assert hist[0]["expression"] == f"{a}×3+{b}" and hist[0]["result"] == expected
    page.reload()
    page.wait_for_load_state("load")
    hist = _history(staging_url)
    assert any(h["expression"] == f"{a}×3+{b}" and h["result"] == expected for h in hist)


@pytest.mark.parametrize("keys,expected", [
    (["2", "+", "3", "×", "4"], "14"),
    (["7", ".", "5", "-", "2", ".", "5"], "5"),
    (["5", "0", "%"], "0.5"),
    ([".", "1", "+", ".", "2"], "0.3"),
    (["9", "÷", "4"], "2.25"),
])
def test_equals_computes_expected_results(page, keys, expected):
    _open(page)
    _press(page, *keys)
    _press(page, "=")
    _wait_result(page, expected)


@pytest.mark.parametrize("keys,message", [
    (["8", "÷", "0"], "Cannot divide by zero"),
    (["5", "+"], "Invalid expression"),
])
def test_equals_shows_error_keeps_expression_saves_nothing(page, staging_url, keys, message):
    _open(page)
    before = _history(staging_url)
    _press(page, *keys)
    typed = _expr(page)
    _press(page, "=")
    _wait_result(page, message)
    assert "error" in (page.locator("#result").get_attribute("class") or "")
    assert _expr(page) == typed, "expression must be kept after an error"
    after = _history(staging_url)
    assert [h["id"] for h in after] == [h["id"] for h in before]
    # user can fix the expression and continue
    _press(page, "DEL")
    if message == "Cannot divide by zero":
        _press(page, "2")
        _press(page, "=")
        _wait_result(page, "4")
    assert "error" not in (page.locator("#result").get_attribute("class") or "")


def test_equals_on_empty_expression_sends_nothing(page):
    _open(page)
    calls = []
    page.on("request", lambda r: calls.append(r) if "/api/calculate" in r.url else None)
    _press(page, "=")
    page.wait_for_timeout(400)
    assert calls == []
    assert _result(page) == "0"


def test_network_error_is_shown(page):
    _open(page)
    page.route("**/api/calculate", lambda route: route.abort())
    _press(page, "1", "+", "1", "=")
    _wait_result(page, "Network error")
    assert "error" in (page.locator("#result").get_attribute("class") or "")
    assert _expr(page) == "1+1"


# ---------------------------------------------------------------- after a result

def test_digit_after_result_starts_new_expression(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    _wait_result(page, "5")
    _press(page, "7")
    assert _expr(page) == "7"
    _press(page, "=")
    _wait_result(page, "7")


def test_operator_after_result_continues_from_result(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    _wait_result(page, "5")
    _press(page, "×")
    assert _expr(page) == "5×"
    _press(page, "2", "=")
    _wait_result(page, "10")
    assert _expr(page) == "5×2"
    for op in ["+", "-", "÷", "%"]:
        _press(page, "AC", "4", "=")
        _wait_result(page, "4")
        _press(page, op)
        assert _expr(page) == "4" + op


def test_repeated_equals_after_result_does_not_duplicate(page, staging_url):
    _open(page)
    n = random.randint(10000, 99999)
    _type_digits(page, n)
    _press(page, "+", "1", "=")
    _wait_result(page, str(n + 1))
    calls = []
    page.on("request", lambda r: calls.append(r) if "/api/calculate" in r.url else None)
    _press(page, "=")
    _press(page, "=")
    page.wait_for_timeout(400)
    assert calls == []
    hist = _history(staging_url)
    assert sum(1 for h in hist if h["expression"] == f"{n}+1") == 1


# ---------------------------------------------------------------- keyboard

def test_keyboard_full_workflow(page):
    _open(page)
    page.locator("body").click(position={"x": 2, "y": 2})
    page.keyboard.type("12*3+4")
    assert _expr(page) == "12×3+4"
    page.keyboard.press("Enter")
    _wait_result(page, "40")
    page.keyboard.type("/8")
    assert _expr(page) == "40÷8"
    page.keyboard.press("=")
    _wait_result(page, "5")
    page.keyboard.type("9-1.5%")
    assert _expr(page) == "9-1.5%"
    page.keyboard.press("Backspace")
    assert _expr(page) == "9-1.5"
    page.keyboard.press("Escape")
    assert _expr(page) == ""
    assert _result(page) == "0"


def test_enter_after_clicking_a_key_calculates_once(page):
    _open(page)
    calls = []
    page.on("request", lambda r: calls.append(r) if "/api/calculate" in r.url else None)
    _press(page, "6", "×", "7")
    page.keyboard.press("Enter")
    _wait_result(page, "42")
    assert _expr(page) == "6×7"
    assert len(calls) == 1


def test_keyboard_ignores_modifier_combos_and_letters(page):
    _open(page)
    page.locator("body").click(position={"x": 2, "y": 2})
    page.keyboard.type("1")
    page.keyboard.press("Control+2")
    page.keyboard.press("Alt+3")
    page.keyboard.type("abc")
    assert _expr(page) == "1"


def test_expression_limited_to_100_characters(page):
    _open(page)
    page.locator("body").click(position={"x": 2, "y": 2})
    page.keyboard.type("1" * 105)
    assert len(_expr(page)) == 100
    _press(page, "2")
    assert len(_expr(page)) == 100


def test_no_console_errors_during_workflow(page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    _open(page)
    _press(page, "3", "+", "4", "=")
    _wait_result(page, "7")
    _press(page, "AC", "DEL", "=")
    page.wait_for_timeout(300)
    assert errors == []
