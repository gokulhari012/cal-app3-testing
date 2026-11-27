"""Browser checks for the calculator buttons and keyboard (run by the orchestrator with --base-url)."""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.e2e

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


def _on_console(errors, msg):
    if msg.type != "error":
        return
    url = (getattr(msg, "location", None) or {}).get("url", "")
    if "favicon" in url:
        return
    errors.append(msg.text)


def _open(page):
    response = page.goto("/")
    assert response is not None and response.status == 200
    page.locator(".keypad").wait_for(state="visible")
    return page


def _key(page, label):
    actions = {"AC": "clear", "DEL": "delete", "=": "equals"}
    if label in actions:
        return page.locator('.keypad button[data-action="%s"]' % actions[label])
    return page.locator('.keypad button[data-value="%s"]' % label)


def _press(page, *labels):
    for label in labels:
        _key(page, label).click()


def _calc_posts(page):
    posts = []
    page.on(
        "request",
        lambda req: posts.append(req) if "/api/calculate" in req.url and req.method == "POST" else None,
    )
    return posts


def test_digits_operators_and_equals(page):
    _open(page)
    _press(page, "1", "2", "×", "3", "+", "4")
    expect(page.locator("#expression")).to_have_text("12×3+4")
    expect(page.locator("#result")).to_have_text("")
    _press(page, "=")
    expect(page.locator("#result")).to_have_text("40")
    expect(page.locator("#result")).not_to_have_class("display-result error")
    expect(page.locator("#expression")).to_have_text("12×3+4")


def test_all_input_keys_append_one_character(page):
    _open(page)
    labels = ["7", "8", "9", "4", "5", "6", "1", "2", "3", "0", ".", "÷", "×", "-", "+", "%"]
    _press(page, *labels)
    expect(page.locator("#expression")).to_have_text("".join(labels))


def test_ac_and_del(page):
    _open(page)
    _press(page, "1", "2", "3")
    _press(page, "DEL")
    expect(page.locator("#expression")).to_have_text("12")
    _press(page, "AC")
    expect(page.locator("#expression")).to_have_text("")
    expect(page.locator("#result")).to_have_text("0")
    _press(page, "DEL")
    expect(page.locator("#expression")).to_have_text("")
    expect(page.locator("#result")).to_have_text("0")


def test_digit_after_result_starts_new_expression(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "7")
    expect(page.locator("#expression")).to_have_text("7")
    expect(page.locator("#result")).to_have_text("")


def test_operator_after_result_continues(page):
    _open(page)
    _press(page, "2", "+", "3", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "×", "2")
    expect(page.locator("#expression")).to_have_text("5×2")
    _press(page, "=")
    expect(page.locator("#result")).to_have_text("10")


def test_errors_are_shown_and_expression_kept(page):
    _open(page)
    result = page.locator("#result")
    _press(page, "8", "÷", "0", "=")
    expect(result).to_have_text("Cannot divide by zero")
    expect(result).to_have_class("display-result error")
    expect(page.locator("#expression")).to_have_text("8÷0")
    _press(page, "AC", "5", "+", "=")
    expect(result).to_have_text("Invalid expression")
    expect(result).to_have_class("display-result error")
    _press(page, "1")
    expect(result).not_to_have_class("display-result error")
    expect(page.locator("#expression")).to_have_text("5+1")


def test_equals_on_empty_expression_sends_nothing(page):
    posts = _calc_posts(page)
    _open(page)
    _press(page, "=")
    page.wait_for_timeout(300)
    expect(page.locator("#result")).to_have_text("0")
    assert posts == []


def test_no_double_submit_after_result(page):
    posts = _calc_posts(page)
    _open(page)
    _press(page, "1", "+", "1", "=")
    expect(page.locator("#result")).to_have_text("2")
    _press(page, "=")
    page.wait_for_timeout(300)
    assert len(posts) == 1


def test_network_failure_shows_network_error(page):
    page.route("**/api/calculate", lambda route: route.abort())
    _open(page)
    _press(page, "1", "+", "1", "=")
    expect(page.locator("#result")).to_have_text("Network error")
    expect(page.locator("#result")).to_have_class("display-result error")


def test_server_error_text_is_shown(page):
    page.route(
        "**/api/calculate",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"error": "Internal server error"}),
        ),
    )
    _open(page)
    _press(page, "1", "+", "1", "=")
    expect(page.locator("#result")).to_have_text("Internal server error")
    expect(page.locator("#result")).to_have_class("display-result error")


def test_html_in_server_reply_is_not_rendered(page):
    page.route(
        "**/api/calculate",
        lambda route: route.fulfill(
            status=400,
            content_type="application/json",
            body=json.dumps({"error": "<b id='injected'>x</b>"}),
        ),
    )
    _open(page)
    _press(page, "1", "=")
    expect(page.locator("#result")).to_have_text("<b id='injected'>x</b>")
    assert page.locator("#injected").count() == 0


def test_length_limit_is_100(page):
    _open(page)
    page.keyboard.type("1" * 101)
    text = page.locator("#expression").text_content()
    assert text == "1" * 100


def test_keyboard_input(page):
    _open(page)
    expression = page.locator("#expression")
    result = page.locator("#result")
    page.keyboard.type("12*3+4")
    expect(expression).to_have_text("12×3+4")
    page.keyboard.press("Enter")
    expect(result).to_have_text("40")
    page.keyboard.type("8/2")
    expect(expression).to_have_text("8÷2")
    page.keyboard.press("Backspace")
    expect(expression).to_have_text("8÷")
    page.keyboard.press("Escape")
    expect(expression).to_have_text("")
    expect(result).to_have_text("0")
    page.keyboard.press("Control+7")
    expect(expression).to_have_text("")
    page.keyboard.type("6%")
    expect(expression).to_have_text("6%")
    page.keyboard.press("=")
    expect(result).to_have_text("0.06")


def test_calculated_event_contract(page):
    _open(page)
    page.evaluate(
        "() => { window.__calcEvents = []; document.addEventListener('calculator:calculated',"
        " (e) => window.__calcEvents.push(e.detail)); }"
    )
    _press(page, "6", "×", "7", "=")
    expect(page.locator("#result")).to_have_text("42")
    events = page.evaluate("() => window.__calcEvents")
    assert events == [{"expression": "6×7", "result": "42"}]


def test_no_console_errors_during_click_session(page):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: _on_console(errors, msg))
    _open(page)
    _press(page, "9", "-", "4", "=")
    expect(page.locator("#result")).to_have_text("5")
    _press(page, "+", "1", "DEL", "2", "=")
    expect(page.locator("#result")).to_have_text("7")
    _press(page, "AC", "3", ".", "5", "×", "4", "=")
    expect(page.locator("#result")).to_have_text("14")
    assert errors == []
