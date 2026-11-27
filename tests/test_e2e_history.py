"""Browser checks for the history panel and Clear History (task #44, REQ-005).

Run by the orchestrator with --base-url pointing at a running server.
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


def _errors(page):
    """Collect page errors and console errors (failed-resource lines are expected for 5xx)."""
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def on_console(msg):
        if msg.type != "error":
            return
        if "Failed to load resource" in msg.text or "favicon" in msg.text:
            return
        errors.append(msg.text)

    page.on("console", on_console)
    return errors


def _requests(page, method):
    seen = []
    page.on("request", lambda req: seen.append(req) if _is_history(req, method) else None)
    return seen


def _stub_get(page, body, status=200, content_type="application/json"):
    """Stub GET /api/history; other methods go to the real server."""
    def handler(route):
        if route.request.method == "GET":
            route.fulfill(status=status, content_type=content_type, body=body)
        else:
            route.continue_()

    page.route(HISTORY, handler)


def _open(page, wait_for_history=True):
    if wait_for_history:
        with page.expect_response(lambda r: _is_history(r.request, "GET")):
            response = page.goto("/")
    else:
        response = page.goto("/")
    assert response is not None and response.status == 200
    page.locator(".keypad").wait_for(state="visible")
    return page


def _reset_server_history(page):
    response = page.request.delete("/api/history")
    assert response.ok


def _key(page, label):
    return page.get_by_role("group", name="Keypad").get_by_role("button", name=label, exact=True)


def _press(page, *labels):
    for label in labels:
        _key(page, label).click()


def _items(page):
    return page.locator("#history-list li")


def _entry(i, expression=None, result=None):
    return {
        "id": i,
        "expression": expression if expression is not None else "%d+0" % i,
        "result": result if result is not None else str(i),
        "created_at": "2026-01-01 00:00:00",
    }


def _wait_until(page, predicate, timeout_ms=5000):
    waited = 0
    while not predicate():
        if waited >= timeout_ms:
            raise AssertionError("condition not met in time")
        page.wait_for_timeout(25)
        waited += 25


# ---- Loading -------------------------------------------------------------

def test_loads_items_in_received_order(page):
    errors = _errors(page)
    data = [_entry(3, "3×3", "9"), _entry(2, "2+2", "4"), _entry(1, "1-1", "0")]
    _stub_get(page, json.dumps(data))
    _open(page)
    expect(_items(page)).to_have_text(["3×3 = 9", "2+2 = 4", "1-1 = 0"])
    expect(page.locator("#history-empty")).to_be_hidden()
    assert errors == []


def test_empty_list_shows_empty_state(page):
    _stub_get(page, "[]")
    _open(page)
    expect(page.locator("#history-empty")).to_be_visible()
    expect(page.locator("#history-empty")).to_have_text("No calculations yet")
    expect(_items(page)).to_have_count(0)


@pytest.mark.parametrize(
    "status,content_type,body",
    [
        (500, "application/json", '{"error": "Internal server error"}'),
        (200, "text/html", "<h1>not json</h1>"),
        (200, "application/json", '{"items": []}'),
        (200, "application/json", "null"),
    ],
)
def test_bad_history_reply_keeps_empty_state(page, status, content_type, body):
    errors = _errors(page)
    _stub_get(page, body, status=status, content_type=content_type)
    _open(page)
    page.wait_for_timeout(200)
    expect(page.locator("#history-empty")).to_be_visible()
    expect(_items(page)).to_have_count(0)
    assert errors == []


def test_invalid_entries_are_skipped(page):
    data = [
        _entry(4, "4×4", "16"),
        {"id": 3, "expression": 5, "result": "5"},
        "text",
        None,
        {"id": 1, "expression": "1+1"},
        _entry(0, "0+0", "0"),
    ]
    _stub_get(page, json.dumps(data))
    _open(page)
    expect(_items(page)).to_have_text(["4×4 = 16", "0+0 = 0"])


def test_server_text_is_rendered_as_text(page):
    payload = "<img src=x onerror=window.__xss=1>"
    _stub_get(page, json.dumps([_entry(1, payload, "<b>1</b>")]))
    _open(page)
    expect(_items(page)).to_have_text([payload + " = <b>1</b>"])
    page.wait_for_timeout(200)
    assert page.locator("#history-list img").count() == 0
    assert page.locator("#history-list b").count() == 0
    assert page.evaluate("() => typeof window.__xss") == "undefined"


def test_limit_of_50_items(page):
    data = [_entry(i) for i in range(60, 0, -1)]
    _stub_get(page, json.dumps(data))
    _open(page)
    expect(_items(page)).to_have_count(50)
    expect(_items(page).first).to_have_text("60+0 = 60")
    _press(page, "6", "×", "7", "=")
    expect(page.locator("#result")).to_have_text("42")
    expect(_items(page).first).to_have_text("6×7 = 42")
    expect(_items(page)).to_have_count(50)
    expect(_items(page).last).to_have_text("12+0 = 12")


# ---- Live updates against the real server -------------------------------

def test_new_results_are_prepended_without_reload(page):
    _reset_server_history(page)
    _open(page)
    expect(page.locator("#history-empty")).to_be_visible()
    page.evaluate("() => { window.__marker = 1; }")
    _press(page, "6", "×", "7", "=")
    expect(_items(page)).to_have_text(["6×7 = 42"])
    expect(page.locator("#history-empty")).to_be_hidden()
    _press(page, "1", "+", "1", "=")
    expect(_items(page)).to_have_text(["1+1 = 2", "6×7 = 42"])
    # Same document, no reload.
    assert page.evaluate("() => window.__marker") == 1


def test_errors_add_nothing(page):
    _stub_get(page, "[]")
    _open(page)
    _press(page, "8", "÷", "0", "=")
    expect(page.locator("#result")).to_have_text("Cannot divide by zero")
    _press(page, "AC", "5", "+", "=")
    expect(page.locator("#result")).to_have_text("Invalid expression")
    expect(_items(page)).to_have_count(0)
    expect(page.locator("#history-empty")).to_be_visible()


def test_stale_response_is_still_prepended(page):
    _stub_get(page, "[]")
    held = []
    page.route("**/api/calculate", lambda route: held.append(route))
    _open(page)
    _press(page, "1", "+", "1", "=")
    _wait_until(page, lambda: len(held) == 1)
    _press(page, "5")
    held[0].continue_()
    expect(_items(page).first).to_have_text("1+1 = 2")
    expect(page.locator("#expression")).to_have_text("1+15")


def test_calculation_during_initial_load_refetches(page):
    _reset_server_history(page)
    gets = _requests(page, "GET")
    held = []

    def handler(route):
        if route.request.method == "GET" and not held:
            held.append(route)
        else:
            route.continue_()

    page.route(HISTORY, handler)
    _open(page, wait_for_history=False)
    _wait_until(page, lambda: len(held) == 1)
    _press(page, "2", "×", "4", "=")
    expect(page.locator("#result")).to_have_text("8")
    expect(_items(page).first).to_have_text("2×4 = 8")
    # The first GET was sent before the calculation, so its reply is stale.
    held[0].fulfill(status=200, content_type="application/json", body="[]")
    _wait_until(page, lambda: len(gets) >= 2)
    expect(_items(page)).to_have_text(["2×4 = 8"])
    expect(page.locator("#history-empty")).to_be_hidden()


def test_history_persists_after_reload(page):
    _reset_server_history(page)
    _open(page)
    _press(page, "6", "×", "7", "=")
    expect(_items(page).first).to_have_text("6×7 = 42")
    page.reload()
    expect(_items(page).first).to_have_text("6×7 = 42")
    expect(page.locator("#history-empty")).to_be_hidden()


# ---- Clear History -------------------------------------------------------

def test_clear_history_empties_list_and_server(page):
    _reset_server_history(page)
    deletes = _requests(page, "DELETE")
    _open(page)
    _press(page, "3", "+", "4", "=")
    expect(_items(page).first).to_have_text("3+4 = 7")
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.get_by_role("button", name="Clear History").click()
    expect(_items(page)).to_have_count(0)
    expect(page.locator("#history-empty")).to_be_visible()
    page.wait_for_timeout(200)
    assert len(deletes) == 1
    assert page.request.get("/api/history").json() == []
    page.reload()
    expect(page.locator("#history-empty")).to_be_visible()
    expect(_items(page)).to_have_count(0)


def test_clear_history_ignores_second_click_while_running(page):
    deletes = _requests(page, "DELETE")
    _stub_get(page, json.dumps([_entry(1, "1+1", "2")]))
    _open(page)
    expect(_items(page)).to_have_count(1)
    page.evaluate(
        "() => { const b = document.getElementById('clear-history'); b.click(); b.click(); }"
    )
    expect(_items(page)).to_have_count(0)
    expect(page.get_by_role("button", name="Clear History")).to_be_enabled()
    page.wait_for_timeout(200)
    assert len(deletes) == 1


@pytest.mark.parametrize("failure", ["status500", "abort"])
def test_clear_history_failure_keeps_list(page, failure):
    errors = _errors(page)

    def handler(route):
        if route.request.method == "GET":
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps([_entry(1, "1+1", "2")]))
        elif failure == "abort":
            route.abort()
        else:
            route.fulfill(status=500, content_type="application/json",
                          body='{"error": "Internal server error"}')

    page.route(HISTORY, handler)
    _open(page)
    expect(_items(page)).to_have_text(["1+1 = 2"])
    page.get_by_role("button", name="Clear History").click()
    page.wait_for_timeout(300)
    expect(_items(page)).to_have_text(["1+1 = 2"])
    expect(page.locator("#history-empty")).to_be_hidden()
    expect(page.get_by_role("button", name="Clear History")).to_be_enabled()
    assert [e for e in errors if "net::" not in e] == []


def test_mouse_click_on_clear_then_enter_calculates(page):
    _stub_get(page, "[]")
    _open(page)
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.get_by_role("button", name="Clear History").click()
    expect(page.get_by_role("button", name="Clear History")).not_to_be_focused()
    page.keyboard.type("2+3")
    page.keyboard.press("Enter")
    expect(page.locator("#result")).to_have_text("5")
    expect(_items(page).first).to_have_text("2+3 = 5")


def test_keyboard_enter_on_clear_clears_without_calculating(page):
    posts = []
    page.on("request", lambda req: posts.append(req)
            if "/api/calculate" in req.url and req.method == "POST" else None)
    _stub_get(page, json.dumps([_entry(1, "1+1", "2")]))
    _open(page)
    expect(_items(page)).to_have_count(1)
    page.keyboard.type("9")
    button = page.get_by_role("button", name="Clear History")
    button.focus()
    with page.expect_response(lambda r: _is_history(r.request, "DELETE")):
        page.keyboard.press("Enter")
    expect(_items(page)).to_have_count(0)
    expect(page.locator("#history-empty")).to_be_visible()
    page.wait_for_timeout(200)
    assert posts == []
    expect(page.locator("#expression")).to_have_text("9")


def test_long_entries_do_not_scroll_horizontally(page):
    long = "9" * 300
    data = [_entry(i, long + "+" + long, long) for i in range(30)]
    for width in (360, 1280):
        page.set_viewport_size({"width": width, "height": 800})
        page.unroute(HISTORY)
        _stub_get(page, json.dumps(data))
        _open(page)
        expect(_items(page)).to_have_count(30)
        assert page.evaluate(
            "() => document.documentElement.scrollWidth <= window.innerWidth"
            " && document.body.scrollWidth <= window.innerWidth"
        ), width
        dims = page.evaluate(
            "() => { const l = document.getElementById('history-list');"
            " return {sh: l.scrollHeight, ch: l.clientHeight}; }"
        )
        assert dims["sh"] > dims["ch"], dims
