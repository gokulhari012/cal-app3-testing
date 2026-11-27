"""Extra browser checks for the history panel (task #44, REQ-005).

Covers gaps not in tests/test_e2e_history.py: newest-first order after a
reload with real server data, network failure on load, Clear during the
initial load, keyboard Space on Clear History, and a full workflow.
"""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

HISTORY = "**/api/history"


def _is_history(req, method):
    return req.url.split("?")[0].endswith("/api/history") and req.method == method


def _page_errors(page):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    return errors


def _open(page):
    with page.expect_response(lambda r: _is_history(r.request, "GET")):
        response = page.goto("/")
    assert response is not None and response.status == 200
    page.locator(".keypad").wait_for(state="visible")


def _reset(page):
    assert page.request.delete("/api/history").ok


def _press(page, *labels):
    pad = page.get_by_role("group", name="Keypad")
    for label in labels:
        pad.get_by_role("button", name=label, exact=True).click()


def _items(page):
    return page.locator("#history-list li")


def _empty(page):
    return page.locator("#history-empty")


def _wait_until(page, predicate, timeout_ms=5000):
    waited = 0
    while not predicate():
        if waited >= timeout_ms:
            raise AssertionError("condition not met in time")
        page.wait_for_timeout(25)
        waited += 25


def test_reload_shows_server_entries_newest_first(page):
    _reset(page)
    for expr in ("1+1", "2×3", "9-4"):
        r = page.request.post("/api/calculate", data={"expression": expr})
        assert r.ok
    _open(page)
    expect(_items(page)).to_have_text(["9-4 = 5", "2×3 = 6", "1+1 = 2"])
    expect(_empty(page)).to_be_hidden()
    page.reload()
    expect(_items(page)).to_have_text(["9-4 = 5", "2×3 = 6", "1+1 = 2"])


def test_items_use_history_item_class(page):
    page.route(HISTORY, lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps([{"id": 1, "expression": "1+2", "result": "3",
                          "created_at": "2026-01-01 00:00:00"}])))
    _open(page)
    expect(_items(page)).to_have_count(1)
    expect(_items(page).first).to_have_class("history-item")


def test_network_failure_on_load_keeps_calculator_working(page):
    errors = _page_errors(page)

    def handler(route):
        if route.request.method == "GET":
            route.abort()
        else:
            route.continue_()

    page.route(HISTORY, handler)
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.locator(".keypad").wait_for(state="visible")
    expect(_empty(page)).to_be_visible()
    expect(_items(page)).to_have_count(0)
    _press(page, "4", "+", "5", "=")
    expect(page.locator("#result")).to_have_text("9")
    expect(_items(page)).to_have_text(["4+5 = 9"])
    assert errors == []


def test_clear_during_initial_load_does_not_restore_rows(page):
    # Server holds one row; the first GET is held until after Clear finishes.
    _reset(page)
    assert page.request.post("/api/calculate", data={"expression": "7+7"}).ok
    held = []
    gets = []

    def handler(route):
        if route.request.method == "GET":
            gets.append(route.request)
            if not held:
                held.append(route)
                return
        route.continue_()

    page.route(HISTORY, handler)
    page.goto("/")
    _wait_until(page, lambda: len(held) == 1)
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.get_by_role("button", name="Clear History").click()
    # Stale reply containing the deleted row.
    held[0].fulfill(status=200, content_type="application/json",
                    body=json.dumps([{"id": 1, "expression": "7+7", "result": "14",
                                      "created_at": "2026-01-01 00:00:00"}]))
    _wait_until(page, lambda: len(gets) >= 2)
    page.wait_for_timeout(200)
    expect(_items(page)).to_have_count(0)
    expect(_empty(page)).to_be_visible()
    assert page.request.get("/api/history").json() == []


def test_space_on_focused_clear_button_clears(page):
    page.route(HISTORY, lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps([{"id": 1, "expression": "1+1", "result": "2",
                          "created_at": "x"}]))
        if route.request.method == "GET"
        else route.fulfill(status=200, content_type="application/json",
                           body='{"success": true}'))
    _open(page)
    expect(_items(page)).to_have_count(1)
    page.get_by_role("button", name="Clear History").focus()
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.keyboard.press("Space")
    expect(_items(page)).to_have_count(0)
    expect(_empty(page)).to_be_visible()


def test_full_workflow_calculate_clear_calculate(page):
    errors = _page_errors(page)
    _reset(page)
    _open(page)
    expect(_empty(page)).to_be_visible()
    page.keyboard.type("6*7")
    page.keyboard.press("Enter")
    expect(_items(page)).to_have_text(["6×7 = 42"])
    _press(page, "AC", "8", "÷", "0", "=")
    expect(page.locator("#result")).to_have_text("Cannot divide by zero")
    expect(_items(page)).to_have_count(1)
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.get_by_role("button", name="Clear History").click()
    expect(_items(page)).to_have_count(0)
    expect(_empty(page)).to_be_visible()
    _press(page, "AC", "2", "+", "2", "=")
    expect(_items(page)).to_have_text(["2+2 = 4"])
    expect(_empty(page)).to_be_hidden()
    page.reload()
    expect(_items(page)).to_have_text(["2+2 = 4"])
    assert errors == []
