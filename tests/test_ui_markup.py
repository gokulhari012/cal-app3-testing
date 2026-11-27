"""Server-rendered markup and static CSS checks for the calculator page (task #42)."""
from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest

EXPECTED_KEYS = [
    "AC", "DEL", "%", "÷",
    "7", "8", "9", "×",
    "4", "5", "6", "-",
    "1", "2", "3", "+",
    "0", ".", "=",
]
EXPECTED_ACTIONS = {"AC": "clear", "DEL": "delete", "=": "equals"}
OPERATORS = {"÷", "×", "-", "+", "%"}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "source", "track", "wbr",
}


class Element:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []
        self.text_parts = []

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def text(self):
        parts = list(self.text_parts)
        for child in self.children:
            parts.append(child.text())
        return "".join(parts)

    def ancestors(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("#root", [], None)
        self.current = self.root
        self.elements = []

    def handle_starttag(self, tag, attrs):
        element = Element(tag, attrs, self.current)
        self.current.children.append(element)
        self.elements.append(element)
        if tag not in VOID_TAGS:
            self.current = element

    def handle_startendtag(self, tag, attrs):
        element = Element(tag, attrs, self.current)
        self.current.children.append(element)
        self.elements.append(element)

    def handle_endtag(self, tag):
        node = self.current
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.current = node.parent

    def handle_data(self, data):
        self.current.text_parts.append(data)


@pytest.fixture
def html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    return response.get_data(as_text=True)


@pytest.fixture
def tree(html):
    builder = TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder


@pytest.fixture
def css(client):
    response = client.get("/static/style.css")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    response.close()
    return text


def by_id(tree, element_id):
    matches = [e for e in tree.elements if e.attrs.get("id") == element_id]
    assert len(matches) == 1, f"expected exactly one #{element_id}, found {len(matches)}"
    return matches[0]


def keypad_buttons(tree):
    keypads = [e for e in tree.elements if "keypad" in e.classes]
    assert len(keypads) == 1
    keypad = keypads[0]
    return [
        e for e in tree.elements
        if e.tag == "button" and keypad in e.ancestors()
    ]


# ---- AC1: buttons ----

def test_keypad_has_exactly_19_buttons_of_type_button(tree):
    buttons = keypad_buttons(tree)
    assert len(buttons) == 19
    assert all(b.attrs.get("type") == "button" for b in buttons)


def test_keypad_button_labels_in_order(tree):
    labels = [b.text().strip() for b in keypad_buttons(tree)]
    assert labels == EXPECTED_KEYS
    assert "−" not in labels  # minus must be ASCII hyphen-minus


def test_each_key_has_exactly_one_data_attribute(tree):
    for button in keypad_buttons(tree):
        label = button.text().strip()
        has_value = "data-value" in button.attrs
        has_action = "data-action" in button.attrs
        assert has_value != has_action, label
        if label in EXPECTED_ACTIONS:
            assert button.attrs["data-action"] == EXPECTED_ACTIONS[label]
        else:
            assert button.attrs["data-value"] == label


def test_key_classes_drive_colour_coding(tree):
    for button in keypad_buttons(tree):
        label = button.text().strip()
        classes = button.classes
        assert "key" in classes, label
        assert "aria-label" not in button.attrs, label
        if label in OPERATORS:
            assert "op" in classes, label
        elif label in ("AC", "DEL"):
            assert "action" in classes, label
        elif label == "=":
            assert "equals" in classes
        else:
            assert "digit" in classes, label
        assert ("span-2" in classes) == (label == "0"), label


# ---- Display and history hooks ----

def test_display_and_history_hooks(tree):
    assert by_id(tree, "expression").text().strip() == ""
    assert by_id(tree, "result").text().strip() == "0"
    history_list = by_id(tree, "history-list")
    assert history_list.tag == "ul"
    assert history_list.children == []
    assert by_id(tree, "history-empty").text().strip() == "No calculations yet"
    clear = by_id(tree, "clear-history")
    assert clear.tag == "button"
    assert clear.attrs.get("type") == "button"
    assert clear.text().strip() == "Clear History"
    assert clear not in keypad_buttons(tree)


def test_calculator_and_history_sections(tree, html):
    assert 'class="app"' in html
    titles = [e for e in tree.elements if e.tag == "title"]
    assert len(titles) == 1 and titles[0].text().strip() == "Student Calculator"
    h1s = [e for e in tree.elements if e.tag == "h1"]
    assert len(h1s) == 1 and h1s[0].text().strip() == "Student Calculator"

    sections = [e for e in tree.elements if e.tag == "section"]
    calculator = [s for s in sections if "calculator" in s.classes]
    history = [s for s in sections if "history" in s.classes]
    assert len(calculator) == 1 and len(history) == 1
    assert calculator[0].attrs.get("aria-labelledby") == h1s[0].attrs.get("id")
    history_heading = by_id(tree, history[0].attrs.get("aria-labelledby"))
    assert history_heading.tag == "h2"
    assert history_heading.text().strip() == "History"
    # Calculator comes first in DOM order (left on desktop, top on mobile).
    assert sections.index(calculator[0]) < sections.index(history[0])
    # "Student Calculator" must name exactly one heading and one region.
    assert html.count("Student Calculator") == 2  # <title> and <h1>


def test_no_inline_scripts_or_styles(tree):
    for element in tree.elements:
        assert "style" not in element.attrs, element.tag
        assert not any(name.startswith("on") for name in element.attrs), element.tag
        if element.tag == "script":
            assert element.attrs.get("src")
            assert element.text().strip() == ""


# ---- AC3: viewport ----

def test_viewport_meta_tag(html, tree):
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    metas = [e for e in tree.elements if e.tag == "meta" and e.attrs.get("name") == "viewport"]
    assert len(metas) == 1


# ---- AC2 / AC3: stylesheet ----

def test_css_has_768px_breakpoint(css):
    assert re.search(r"@media\s*\(\s*min-width\s*:\s*768px\s*\)", css)
    assert not re.search(r"max-width\s*:\s*767", css)


def test_css_keypad_is_four_column_grid(css):
    match = re.search(r"\.keypad\s*\{([^}]*)\}", css)
    assert match
    body = match.group(1)
    assert re.search(r"display\s*:\s*grid", body)
    assert re.search(r"grid-template-columns\s*:\s*repeat\(\s*4", body)
    assert re.search(r"\.span-2\s*\{[^}]*grid-column\s*:\s*span\s+2", css)


def test_css_colour_codes_key_types(css):
    for selector in (r"\.key\.op", r"\.key\.action", r"\.key\.equals"):
        assert re.search(selector + r"\s*\{[^}]*background", css), selector


def test_css_prevents_horizontal_overflow(css):
    assert "overflow-wrap: anywhere" in css
    assert not re.search(r"overflow-x\s*:\s*hidden", css)
    assert not re.search(r"overflow\s*:\s*hidden", css)


def test_css_has_no_fixed_widths_above_320px(css):
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    stripped = re.sub(r"minmax\([^)]*\)", "", stripped)
    stripped = re.sub(r"@media[^{]*\{", "@media {", stripped)
    for match in re.finditer(r"(?<![-\w])(?:min-)?width\s*:\s*(\d+(?:\.\d+)?)px", stripped):
        assert float(match.group(1)) <= 320, match.group(0)


def test_css_supports_hidden_attribute_and_no_order_hacks(css):
    assert re.search(r"\[hidden\]\s*\{[^}]*display\s*:\s*none\s*!important", css)
    assert not re.search(r"(?<![-\w])order\s*:", css)
    assert not re.search(r"float\s*:", css)
    assert not re.search(r"position\s*:\s*absolute", css)
