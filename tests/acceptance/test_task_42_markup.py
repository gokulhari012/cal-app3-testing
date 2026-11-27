"""Acceptance tests for task #42 (markup) against the running staging server via HTTP."""
from __future__ import annotations

import os
import re
import urllib.request
from html.parser import HTMLParser

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.acceptance]

BASE_URL = os.environ.get("APP_BASE_URL", "http://127.0.0.1:5055").rstrip("/")

EXPECTED_VALUES = ["%", "÷", "7", "8", "9", "×", "4", "5", "6", "-", "1", "2", "3", "+", "0", "."]
EXPECTED_ACTIONS = ["clear", "delete", "equals"]


def _get(path):
    with urllib.request.urlopen(BASE_URL + path, timeout=10) as resp:
        return resp.status, resp.headers, resp.read().decode("utf-8")


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.keypad_buttons = []
        self.metas = []
        self.ids = {}
        self.links = []
        self._keypad_depth = None
        self._current_btn = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.metas.append(a)
            return
        if tag == "link":
            self.links.append(a)
            return
        if "id" in a:
            self.ids[a["id"]] = (tag, a)
        self.stack.append(tag)
        if "keypad" in (a.get("class") or "").split() and self._keypad_depth is None:
            self._keypad_depth = len(self.stack)
        if tag == "button" and self._keypad_depth is not None:
            self._current_btn = {"attrs": a, "text": ""}

    def handle_data(self, data):
        if self._current_btn is not None:
            self._current_btn["text"] += data

    def handle_endtag(self, tag):
        if tag in ("meta", "link"):
            return
        if tag == "button" and self._current_btn is not None:
            self.keypad_buttons.append(self._current_btn)
            self._current_btn = None
        if self._keypad_depth is not None and len(self.stack) == self._keypad_depth:
            self._keypad_depth = None
        if self.stack:
            self.stack.pop()


@pytest.fixture(scope="module")
def page_html():
    status, headers, body = _get("/")
    assert status == 200
    assert "text/html" in headers.get("Content-Type", "")
    return body


@pytest.fixture(scope="module")
def parsed(page_html):
    p = _Collector()
    p.feed(page_html)
    return p


def test_index_served_with_19_keypad_buttons(parsed):
    assert len(parsed.keypad_buttons) == 19
    for btn in parsed.keypad_buttons:
        attrs = btn["attrs"]
        assert attrs.get("type") == "button"
        assert ("data-value" in attrs) ^ ("data-action" in attrs), attrs


def test_all_expected_button_data_attributes_present(parsed):
    values = [b["attrs"]["data-value"] for b in parsed.keypad_buttons if "data-value" in b["attrs"]]
    actions = [b["attrs"]["data-action"] for b in parsed.keypad_buttons if "data-action" in b["attrs"]]
    assert sorted(values) == sorted(EXPECTED_VALUES)
    assert sorted(actions) == sorted(EXPECTED_ACTIONS)
    for b in parsed.keypad_buttons:
        assert b["text"].strip(), "every key needs a visible label"


def test_display_and_history_panel_markup(parsed):
    for element_id in ("expression", "result", "history-list", "history-empty", "clear-history"):
        assert element_id in parsed.ids, element_id
    assert parsed.ids["history-list"][0] in ("ul", "ol")
    assert parsed.ids["clear-history"][0] == "button"


def test_viewport_meta_tag_present(parsed):
    viewport = [m for m in parsed.metas if (m.get("name") or "").lower() == "viewport"]
    assert len(viewport) == 1
    content = viewport[0].get("content", "").replace(" ", "")
    assert "width=device-width" in content
    assert "initial-scale=1" in content


def test_stylesheet_served_with_768px_breakpoint(page_html):
    m = re.search(r'href="([^"]*style\.css[^"]*)"', page_html)
    assert m, "stylesheet link missing"
    status, headers, css = _get(m.group(1))
    assert status == 200
    assert "text/css" in headers.get("Content-Type", "")
    assert re.search(r"@media[^{]*min-width:\s*768px", css)


def test_page_reload_consistent(page_html):
    _, _, again = _get("/")
    p = _Collector()
    p.feed(again)
    assert len(p.keypad_buttons) == 19
