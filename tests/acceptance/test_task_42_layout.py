"""Browser acceptance tests for task #42: responsive layout on the staging server."""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.acceptance]

pytest.importorskip("playwright.sync_api")


def _boxes(page):
    calc = page.locator("section.calculator").bounding_box()
    hist = page.locator("section.history").bounding_box()
    assert calc is not None and hist is not None
    return calc, hist


def _open(page, width, height=800):
    page.set_viewport_size({"width": width, "height": height})
    resp = page.goto("/")
    assert resp is not None and resp.status == 200
    page.wait_for_load_state("load")


def test_browser_19_buttons_visible(page):
    # Stub an empty history so the empty-state message is shown deterministically.
    page.route(
        "**/api/history",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]"),
    )
    _open(page, 1280)
    keys = page.locator(".keypad button")
    assert keys.count() == 19
    for i in range(19):
        assert keys.nth(i).is_visible()
    for label in ["AC", "DEL", "%", "÷", "×", "-", "+", "=", ".", "0", "1", "2", "3",
                  "4", "5", "6", "7", "8", "9"]:
        assert page.locator(".keypad button", has_text=label).count() >= 1, label
    assert page.locator("#clear-history").is_visible()
    assert page.locator("#history-empty").is_visible()


@pytest.mark.parametrize("width", [768, 1024, 1280])
def test_side_by_side_at_768_and_wider(page, width):
    _open(page, width)
    calc, hist = _boxes(page)
    # calculator left, history right, on the same row
    assert calc["x"] + calc["width"] <= hist["x"] + 1
    assert abs(calc["y"] - hist["y"]) < 2
    assert hist["width"] > 100


@pytest.mark.parametrize("width", [767, 600, 414, 360])
def test_history_stacks_below_under_768(page, width):
    _open(page, width)
    calc, hist = _boxes(page)
    assert hist["y"] >= calc["y"] + calc["height"] - 1
    # stacked: they overlap horizontally (same column)
    assert abs(calc["x"] - hist["x"]) < 2


def test_layout_switches_on_resize(page):
    _open(page, 1024)
    calc, hist = _boxes(page)
    assert hist["x"] >= calc["x"] + calc["width"] - 1
    page.set_viewport_size({"width": 500, "height": 800})
    calc, hist = _boxes(page)
    assert hist["y"] >= calc["y"] + calc["height"] - 1


@pytest.mark.parametrize("width", [360, 320])
def test_no_horizontal_scroll_on_small_screens(page, width):
    _open(page, width)
    dims = page.evaluate(
        "() => ({sw: document.documentElement.scrollWidth,"
        " cw: document.documentElement.clientWidth,"
        " bsw: document.body.scrollWidth})"
    )
    assert dims["sw"] <= dims["cw"], dims
    assert dims["bsw"] <= dims["cw"], dims
    page.evaluate("() => window.scrollTo(100, 0)")
    assert page.evaluate("() => window.scrollX") == 0
    # every key fits inside the viewport
    rights = page.evaluate(
        "() => Array.from(document.querySelectorAll('.keypad button, #clear-history'))"
        ".map(b => b.getBoundingClientRect().right)"
    )
    assert rights and max(rights) <= width + 0.5


def test_viewport_meta_in_rendered_dom(page):
    _open(page, 360)
    content = page.locator('meta[name="viewport"]').get_attribute("content")
    assert content is not None
    assert "width=device-width" in content.replace(" ", "")
