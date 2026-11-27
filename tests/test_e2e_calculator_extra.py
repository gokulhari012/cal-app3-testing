"""Extra browser checks for task #43: in-flight requests, focus/keyboard rules, regressions.

Run by the orchestrator with --base-url pointing at a running server.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


def _open(page):
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.get_by_role("group", name="Keypad").wait_for(state="visible")
    return page


def _key(page, label):
    return page.get_by_role("group", name="Keypad").get_by_role("button", name=label, exact=True)


def _press(page, *labels):
    for label in labels:
        _key(page, label).click()


def _calc_posts(page):
    posts = []

    def on_request(req):
        if "/api/calculate" in req.url and req.method == "POST":
            posts.append(req)

    page.on("request", on_request)
    return posts


def _hold_calculate(page):
    held = []
    page.route("**/api/calculate", lambda route: held.append(route))
    return held


def _wait_until(page, predicate, timeout_ms=5000):
    waited = 0
    while not predicate():
        if waited >= timeout_ms:
            raise AssertionError("condition not met in time")
        page.wait_for_timeout(25)
        waited += 25


def test_equals_while_request_in_flight_sends_one_request(page):
    held = _hold_calculate(page)
    _open(page)
    _press(page, "1", "+", "1", "=")
    _wait_until(page, lambda: len(held) == 1)
    _press(page, "=")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert len(held) == 1
    held[0].continue_()
    expect(page.locator("#result")).to_have_text("2")


def test_stale_response_does_not_overwrite_new_edit(page):
    held = _hold_calculate(page)
    _open(page)
    page.evaluate(
        "() => { window.__calcEvents = []; document.addEventListener('calculator:calculated',"
        " (e) => window.__calcEvents.push(e.detail)); }"
    )
    _press(page, "1", "+", "1", "=")
    _wait_until(page, lambda: len(held) == 1)
    _press(page, "5")
    expect(page.locator("#expression")).to_have_text("1+15")
    held[0].continue_()
    # The saved row is still announced to the history panel ...
    page.wait_for_function("() => window.__calcEvents.length === 1")
    assert page.evaluate("() => window.__calcEvents") == [{"expression": "1+1", "result": "2"}]
    # ... but the display keeps the user's newer edit.
    expect(page.locator("#expression")).to_have_text("1+15")
    expect(page.locator("#result")).to_have_text("")
    # A fresh = on the edited expression is allowed.
    page.unroute("**/api/calculate")
    _press(page, "=")
    expect(page.locator("#result")).to_have_text("16")


def test_enter_on_clear_history_button_does_not_calculate(page):
    posts = _calc_posts(page)
    _open(page)
    page.keyboard.type("1+1")
    expect(page.locator("#expression")).to_have_text("1+1")
    page.get_by_role("button", name="Clear History").focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert posts == []
    expect(page.locator("#expression")).to_have_text("1+1")
    expect(page.locator("#result")).to_have_text("")


def test_enter_on_focused_keypad_key_calculates_instead_of_clicking(page):
    _open(page)
    page.keyboard.type("2+2")
    _key(page, "7").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#result")).to_have_text("4")
    expect(page.locator("#expression")).to_have_text("2+2")


def test_space_on_focused_keypad_key_activates_it(page):
    _open(page)
    _key(page, "7").focus()
    page.keyboard.press(" ")
    expect(page.locator("#expression")).to_have_text("7")
    # Keyboard activation keeps focus on the key.
    expect(_key(page, "7")).to_be_focused()


def test_pointer_click_drops_focus_from_key(page):
    _open(page)
    _press(page, "3")
    expect(_key(page, "3")).not_to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#result")).to_have_text("3")
    expect(page.locator("#expression")).to_have_text("3")


def test_unary_minus_without_previous_result(page):
    _open(page)
    _press(page, "-", "5", "+", "8")
    expect(page.locator("#expression")).to_have_text("-5+8")
    _press(page, "=")
    expect(page.locator("#result")).to_have_text("3")


def test_percent_key(page):
    _open(page)
    _press(page, "5", "0", "%", "=")
    expect(page.locator("#result")).to_have_text("0.5")


def test_del_after_result_edits_evaluated_expression(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "DEL")
    expect(page.locator("#expression")).to_have_text("2+")
    expect(page.locator("#result")).to_have_text("")
    _press(page, "4", "=")
    expect(page.locator("#result")).to_have_text("6")


def test_del_after_error_clears_error_state(page):
    _open(page)
    result = page.locator("#result")
    _press(page, "8", "÷", "0", "=")
    expect(result).to_have_text("Cannot divide by zero")
    _press(page, "DEL")
    expect(page.locator("#expression")).to_have_text("8÷")
    expect(result).not_to_have_class("display-result error")
    expect(result).to_have_text("")


def test_operator_after_error_does_not_reuse_old_result(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "7", "÷", "0", "=")
    expect(page.locator("#result")).to_have_text("Cannot divide by zero")
    _press(page, "+")
    expect(page.locator("#expression")).to_have_text("7÷0+")


def test_ac_after_result_forgets_last_result(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "AC", "+")
    expect(page.locator("#expression")).to_have_text("+")


def test_chained_results(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "×", "2", "=")
    expect(page.locator("#result")).to_have_text("10")
    _press(page, "-", "4", "=")
    expect(page.locator("#result")).to_have_text("6")
    expect(page.locator("#expression")).to_have_text("10-4")


def test_retry_after_error_is_allowed(page):
    posts = _calc_posts(page)
    _open(page)
    _press(page, "5", "+", "=")
    expect(page.locator("#result")).to_have_text("Invalid expression")
    _press(page, "=")
    _wait_until(page, lambda: len(posts) == 2)
    expect(page.locator("#result")).to_have_text("Invalid expression")


def test_length_limit_via_keypad_clicks(page):
    _open(page)
    page.keyboard.type("9" * 100)
    _press(page, "+")
    expect(page.locator("#expression")).to_have_text("9" * 100)
    _press(page, "DEL", "+")
    expect(page.locator("#expression")).to_have_text("9" * 99 + "+")


def test_history_panel_prepends_calculation(page):
    # REQ-005: a successful = adds the entry to the top of the history panel.
    page.route(
        "**/api/history",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]")
        if route.request.method == "GET" else route.continue_(),
    )
    _open(page)
    expect(page.get_by_text("No calculations yet")).to_be_visible()
    _press(page, "6", "×", "7", "=")
    expect(page.locator("#result")).to_have_text("42")
    expect(page.locator("#history-list li").first).to_have_text("6×7 = 42")
    expect(page.get_by_text("No calculations yet")).to_be_hidden()


def test_reload_resets_display(page):
    _open(page)
    _press(page, "6", "×", "7", "=")
    expect(page.locator("#result")).to_have_text("42")
    page.reload()
    expect(page.locator("#expression")).to_have_text("")
    expect(page.locator("#result")).to_have_text("0")


def test_server_reply_without_json_shows_generic_error(page):
    page.route(
        "**/api/calculate",
        lambda route: route.fulfill(status=502, content_type="text/html", body="<h1>Bad gateway</h1>"),
    )
    _open(page)
    _press(page, "1", "=")
    expect(page.locator("#result")).to_have_text("Something went wrong")
    expect(page.locator("#result")).to_have_class("display-result error")
    expect(page.locator("#expression")).to_have_text("1")
