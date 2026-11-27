"""Extra browser checks for task #42 (keys, breakpoint edges, overflow)."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

KEY_NAMES = [
    "AC", "DEL", "%", "÷", "7", "8", "9", "×", "4", "5", "6", "-",
    "1", "2", "3", "+", "0", ".", "=",
]


def _boxes(page):
    calc = page.locator("section.calculator").bounding_box()
    hist = page.locator("section.history").bounding_box()
    assert calc is not None and hist is not None
    return calc, hist


def _no_hscroll(page):
    return page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
        " && document.body.scrollWidth <= window.innerWidth"
    )


def test_every_key_reachable_by_accessible_name(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    page.set_viewport_size({"width": 360, "height": 740})
    page.goto("/")
    keypad = page.get_by_role("group", name="Keypad")
    sync_api.expect(keypad.get_by_role("button")).to_have_count(19)
    for name in KEY_NAMES:
        sync_api.expect(keypad.get_by_role("button", name=name, exact=True)).to_be_visible()


def test_layout_switches_on_live_resize(page):
    page.set_viewport_size({"width": 1024, "height": 800})
    page.goto("/")
    calc, hist = _boxes(page)
    assert hist["x"] >= calc["x"] + calc["width"] - 0.5
    page.set_viewport_size({"width": 767, "height": 800})
    page.wait_for_function(
        "document.querySelector('section.history').getBoundingClientRect().top >="
        " document.querySelector('section.calculator').getBoundingClientRect().bottom - 0.5"
    )
    calc, hist = _boxes(page)
    assert hist["y"] >= calc["y"] + calc["height"] - 0.5
    page.set_viewport_size({"width": 768, "height": 800})
    page.wait_for_function(
        "document.querySelector('section.history').getBoundingClientRect().left >="
        " document.querySelector('section.calculator').getBoundingClientRect().right - 0.5"
    )
    calc, hist = _boxes(page)
    assert abs(hist["y"] - calc["y"]) < 1


def test_desktop_calculator_column_width_bounds(page):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto("/")
    calc, hist = _boxes(page)
    assert 300 - 0.5 <= calc["width"] <= 400 + 0.5
    assert hist["width"] > 0
    assert _no_hscroll(page)


@pytest.mark.parametrize("width", [320, 360, 767, 768])
def test_no_horizontal_scroll_at_narrow_widths(page, width):
    page.set_viewport_size({"width": width, "height": 740})
    page.goto("/")
    assert _no_hscroll(page), width


def test_long_unbreakable_content_does_not_cause_horizontal_scroll(page):
    page.set_viewport_size({"width": 360, "height": 740})
    page.goto("/")
    page.evaluate(
        """() => {
            const long = '9'.repeat(300);
            document.getElementById('expression').textContent = long + '×' + long;
            document.getElementById('result').textContent = long;
            const li = document.createElement('li');
            li.textContent = long + ' = ' + long;
            document.getElementById('history-list').appendChild(li);
        }"""
    )
    assert _no_hscroll(page)


def test_zero_key_spans_two_columns_and_colours_differ(page):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto("/")
    zero = page.locator(".keypad button[data-value='0']").bounding_box()
    dot = page.locator(".keypad button[data-value='.']").bounding_box()
    assert zero is not None and dot is not None
    assert zero["width"] > dot["width"] * 1.8
    colours = page.evaluate(
        """() => ['.key.digit', '.key.op', '.key.action', '.key.equals'].map(
            s => getComputedStyle(document.querySelector(s)).backgroundColor)"""
    )
    assert len(set(colours)) == 4, colours


def test_history_hidden_attribute_hides_empty_state(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    # Stub an empty history so the panel starts in its empty state.
    page.route(
        "**/api/history",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]"),
    )
    page.goto("/")
    empty = page.locator("#history-empty")
    sync_api.expect(empty).to_be_visible()
    page.evaluate("document.getElementById('history-empty').hidden = true")
    sync_api.expect(empty).to_be_hidden()


def test_layout_persists_after_reload(page):
    page.set_viewport_size({"width": 360, "height": 740})
    page.goto("/")
    page.reload()
    calc, hist = _boxes(page)
    assert hist["y"] >= calc["y"] + calc["height"] - 0.5
    assert page.locator(".keypad button").count() == 19
