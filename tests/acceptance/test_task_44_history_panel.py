"""Acceptance tests for task #44 / REQ-005: history panel with Clear History.

Browser workflows run with Playwright against the staging server
(APP_BASE_URL / --base-url, default http://127.0.0.1:5055). Absolute URLs are
used so the tests work whether or not --base-url is passed.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.acceptance]

pytest.importorskip("playwright.sync_api")

EMPTY_TEXT = "No calculations yet"


@pytest.fixture
def staging_url(request):
    url = None
    try:
        url = request.getfixturevalue("base_url")
    except Exception:  # pragma: no cover - plugin missing
        url = None
    url = url or os.environ.get("APP_BASE_URL") or "http://127.0.0.1:5055"
    return url.rstrip("/")


# ----------------------------------------------------------------- API helpers

def _req(staging_url, method, path, body=None):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(staging_url + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _api_history(staging_url):
    status, data = _req(staging_url, "GET", "/api/history")
    assert status == 200
    return data


def _api_clear(staging_url):
    status, data = _req(staging_url, "DELETE", "/api/history")
    assert status == 200 and data == {"success": True}


def _api_calc(staging_url, expression):
    status, data = _req(staging_url, "POST", "/api/calculate", {"expression": expression})
    assert status == 200, data
    return data


@pytest.fixture
def clean_history(staging_url):
    _api_clear(staging_url)
    yield
    _api_clear(staging_url)


# ------------------------------------------------------------- browser helpers

def _open(page, staging_url, width=1280):
    page.set_viewport_size({"width": width, "height": 900})
    resp = page.goto(staging_url + "/")
    assert resp is not None and resp.status == 200
    page.wait_for_load_state("networkidle")


def _press(page, *labels):
    for label in labels:
        page.locator(
            f"xpath=//div[contains(@class,'keypad')]//button[normalize-space(text())='{label}']"
        ).first.click()


def _items(page):
    return [t.strip() for t in page.locator("#history-list > li").all_text_contents()]


def _wait_count(page, n, timeout=5000):
    page.wait_for_function(
        "n => document.querySelectorAll('#history-list > li').length === n",
        arg=n, timeout=timeout)


def _wait_result(page, text):
    page.wait_for_function(
        "t => document.getElementById('result').textContent === t", arg=text, timeout=5000)


def _empty_visible(page):
    return page.locator("#history-empty").is_visible()


# ======================================================================= tests

def test_history_loads_on_page_open_newest_first(page, staging_url, clean_history):
    _api_calc(staging_url, "1+1")
    _api_calc(staging_url, "12×3+4")
    _api_calc(staging_url, "9÷3")
    _open(page, staging_url)
    _wait_count(page, 3)
    assert _items(page) == ["9÷3 = 3", "12×3+4 = 40", "1+1 = 2"]
    assert not _empty_visible(page)
    # Matches what the server returns, in the same order.
    server = [f"{e['expression']} = {e['result']}" for e in _api_history(staging_url)]
    assert _items(page) == server


def test_empty_state_shown_when_no_history(page, staging_url, clean_history):
    _open(page, staging_url)
    assert _items(page) == []
    assert _empty_visible(page)
    assert page.locator("#history-empty").text_content().strip() == EMPTY_TEXT


def test_successful_calculation_added_to_top_immediately_and_persists(page, staging_url, clean_history):
    _open(page, staging_url)
    assert _empty_visible(page)
    navigations = []
    page.on("framenavigated", lambda f: navigations.append(f.url) if f == page.main_frame else None)

    _press(page, "2", "+", "3", "=")
    _wait_result(page, "5")
    _wait_count(page, 1)
    assert _items(page) == ["2+3 = 5"]
    assert not _empty_visible(page)

    # Operator continues from the result: 5×2 = 10, goes on top.
    _press(page, "×", "2", "=")
    _wait_result(page, "10")
    _wait_count(page, 2)
    assert _items(page) == ["5×2 = 10", "2+3 = 5"]

    # Keyboard calculation also updates the panel.
    page.keyboard.press("Escape")
    page.keyboard.type("7-4")
    page.keyboard.press("Enter")
    _wait_result(page, "3")
    _wait_count(page, 3)
    assert _items(page)[0] == "7-4 = 3"
    assert navigations == [], "history must update without a page reload"

    # Persisted on the server and still shown after reload.
    page.reload()
    page.wait_for_load_state("networkidle")
    _wait_count(page, 3)
    assert _items(page) == ["7-4 = 3", "5×2 = 10", "2+3 = 5"]


def test_failed_calculation_not_added(page, staging_url, clean_history):
    _api_calc(staging_url, "4+4")
    _open(page, staging_url)
    _wait_count(page, 1)
    _press(page, "8", "÷", "0", "=")
    _wait_result(page, "Cannot divide by zero")
    _press(page, "AC", "5", "+", "=")
    _wait_result(page, "Invalid expression")
    page.wait_for_timeout(300)
    assert _items(page) == ["4+4 = 8"]
    assert len(_api_history(staging_url)) == 1


def test_clear_history_empties_ui_and_database(page, staging_url, clean_history):
    _api_calc(staging_url, "1+2")
    _api_calc(staging_url, "3+4")
    _open(page, staging_url)
    _wait_count(page, 2)
    button = page.locator("#clear-history")
    assert button.is_visible()
    assert button.text_content().strip() == "Clear History"

    with page.expect_response(
            lambda r: r.url.endswith("/api/history") and r.request.method == "DELETE") as info:
        button.click()
    assert info.value.status == 200
    _wait_count(page, 0)
    assert _empty_visible(page)
    assert _api_history(staging_url) == []

    # Still empty after reload.
    page.reload()
    page.wait_for_load_state("networkidle")
    assert _items(page) == []
    assert _empty_visible(page)

    # Calculator keeps working after clearing, and new item shows up.
    _press(page, "6", "×", "7", "=")
    _wait_result(page, "42")
    _wait_count(page, 1)
    assert _items(page) == ["6×7 = 42"]


def test_clear_history_failure_keeps_list(page, staging_url, clean_history):
    _api_calc(staging_url, "2+2")
    _open(page, staging_url)
    _wait_count(page, 1)

    def fail_delete(route):
        if route.request.method == "DELETE":
            route.fulfill(status=500, content_type="application/json", body='{"error": "x"}')
        else:
            route.continue_()

    page.route(re.compile(r".*/api/history$"), fail_delete)
    page.locator("#clear-history").click()
    page.wait_for_timeout(500)
    assert _items(page) == ["2+2 = 4"]
    assert not _empty_visible(page)
    assert len(_api_history(staging_url)) == 1


def test_history_load_failure_calculator_still_works(page, staging_url, clean_history):
    def fail_get(route):
        if route.request.method == "GET":
            route.abort()
        else:
            route.continue_()

    page.route(re.compile(r".*/api/history$"), fail_get)
    _open(page, staging_url)
    assert _items(page) == []
    _press(page, "1", "+", "1", "=")
    _wait_result(page, "2")
    _wait_count(page, 1)
    assert _items(page) == ["1+1 = 2"]


def test_history_text_rendered_with_textcontent_not_html(page, staging_url, clean_history):
    evil = [{"id": 1, "expression": "<img src=x onerror=\"window.__xss=1\">",
             "result": "<b>bold</b>", "created_at": "2026-01-01T00:00:00"}]

    def fake(route):
        if route.request.method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps(evil))
        else:
            route.continue_()

    page.route(re.compile(r".*/api/history$"), fake)
    _open(page, staging_url)
    _wait_count(page, 1)
    assert _items(page) == ['<img src=x onerror="window.__xss=1"> = <b>bold</b>']
    assert page.locator("#history-list img").count() == 0
    assert page.locator("#history-list b").count() == 0
    assert page.evaluate("() => window.__xss === undefined")


def test_history_panel_shows_at_most_50(page, staging_url, clean_history):
    for i in range(1, 56):
        _api_calc(staging_url, f"{i}+0")
    _open(page, staging_url)
    _wait_count(page, 50)
    items = _items(page)
    assert items[0] == "55+0 = 55"
    assert items[-1] == "6+0 = 6"
    _press(page, "9", "+", "1", "=")
    _wait_result(page, "10")
    page.wait_for_function(
        "() => document.querySelector('#history-list > li').textContent.trim() === '9+1 = 10'",
        timeout=5000)
    page.wait_for_timeout(300)
    assert len(_items(page)) == 50


def test_history_panel_on_mobile_viewport(page, staging_url, clean_history):
    _api_calc(staging_url, "5-2")
    _open(page, staging_url, width=360)
    _wait_count(page, 1)
    assert page.locator("#history-list > li").first.is_visible()
    calc = page.locator(".calculator").bounding_box()
    hist = page.locator(".history").bounding_box()
    assert calc and hist and hist["y"] >= calc["y"] + calc["height"] - 1
    page.locator("#clear-history").click()
    _wait_count(page, 0)
    assert _empty_visible(page)


def test_history_persists_across_app_restart(tmp_path):
    """Server-side persistence: a new app instance on the same DB file keeps entries."""
    import app as app_module

    db = str(tmp_path / "persist.db")
    first = app_module.create_app({"TESTING": True, "DATABASE": db})
    c1 = first.test_client()
    assert c1.post("/api/calculate", json={"expression": "2+3"}).status_code == 200
    assert c1.post("/api/calculate", json={"expression": "4×5"}).status_code == 200

    second = app_module.create_app({"TESTING": True, "DATABASE": db})
    c2 = second.test_client()
    data = c2.get("/api/history").get_json()
    assert [(e["expression"], e["result"]) for e in data] == [("4×5", "20"), ("2+3", "5")]
    assert c2.delete("/api/history").get_json() == {"success": True}

    third = app_module.create_app({"TESTING": True, "DATABASE": db})
    assert third.test_client().get("/api/history").get_json() == []
