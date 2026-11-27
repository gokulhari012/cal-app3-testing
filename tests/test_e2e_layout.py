"""Browser layout checks for the calculator page (run by the orchestrator with --base-url)."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

DESKTOP_VIEWPORTS = [(1280, 800), (768, 1024)]
MOBILE_VIEWPORTS = [(767, 1024), (360, 740)]


def _on_console(errors, msg):
    if msg.type != "error":
        return
    # Browsers request /favicon.ico on their own; the app has none, which is fine.
    url = (getattr(msg, "location", None) or {}).get("url", "")
    if "favicon" in url:
        return
    errors.append(msg.text)


def _open(page, width, height):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: _on_console(errors, msg))
    page.set_viewport_size({"width": width, "height": height})
    response = page.goto("/")
    assert response is not None and response.status == 200
    calculator = page.locator("section.calculator")
    history = page.locator("section.history")
    calculator.wait_for(state="visible")
    history.wait_for(state="visible")
    return calculator.bounding_box(), history.bounding_box(), errors


@pytest.mark.parametrize("width,height", DESKTOP_VIEWPORTS)
def test_side_by_side_at_768_and_wider(page, width, height):
    calc, hist, errors = _open(page, width, height)
    assert calc is not None and hist is not None
    assert hist["x"] >= calc["x"] + calc["width"] - 0.5
    assert abs(hist["y"] - calc["y"]) < 1
    assert errors == []


@pytest.mark.parametrize("width,height", MOBILE_VIEWPORTS)
def test_history_stacks_below_under_768(page, width, height):
    calc, hist, errors = _open(page, width, height)
    assert calc is not None and hist is not None
    assert hist["y"] >= calc["y"] + calc["height"] - 0.5
    assert abs(hist["x"] - calc["x"]) < 1
    assert errors == []


def test_no_horizontal_scroll_at_360(page):
    _open(page, 360, 740)
    scroll_width = page.evaluate("document.documentElement.scrollWidth")
    inner_width = page.evaluate("window.innerWidth")
    assert scroll_width <= inner_width
    buttons = page.locator(".keypad button")
    assert buttons.count() == 19
    for index in range(19):
        box = buttons.nth(index).bounding_box()
        assert box is not None
        assert box["x"] >= 0
        assert box["x"] + box["width"] <= 360


@pytest.mark.parametrize("width,height", [(360, 740), (1280, 800)])
def test_all_buttons_visible(page, width, height):
    sync_api = pytest.importorskip("playwright.sync_api")
    _open(page, width, height)
    buttons = page.locator(".keypad button")
    sync_api.expect(buttons).to_have_count(19)
    for index in range(19):
        sync_api.expect(buttons.nth(index)).to_be_visible()
    sync_api.expect(page.get_by_role("button", name="Clear History")).to_be_visible()
    sync_api.expect(page.locator("#history-empty")).to_have_text("No calculations yet")
