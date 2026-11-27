"""Extra server-side checks for the task #42 page and stylesheet."""
from __future__ import annotations

import re


def test_page_links_stylesheet_and_script_that_exist(client):
    html = client.get("/").get_data(as_text=True)
    css_href = re.search(r'<link rel="stylesheet" href="([^"]+)"', html)
    js_src = re.search(r'<script src="([^"]+)"', html)
    assert css_href and js_src
    for url in (css_href.group(1), js_src.group(1)):
        resp = client.get(url)
        assert resp.status_code == 200, url
        resp.close()


def test_page_is_utf8_and_keeps_operator_symbols(client):
    resp = client.get("/")
    assert "charset=utf-8" in resp.headers.get("Content-Type", "").lower()
    html = resp.get_data(as_text=True)
    assert '<meta charset="utf-8">' in html
    assert 'data-value="÷"' in html and 'data-value="×"' in html
    assert 'data-value="-"' in html


def test_exactly_19_data_keys_on_page(client):
    html = client.get("/").get_data(as_text=True)
    values = re.findall(r'data-value="', html)
    actions = re.findall(r'data-action="', html)
    assert len(values) + len(actions) == 19
    assert len(actions) == 3


def test_page_is_static_and_stable_across_requests(client):
    first = client.get("/").get_data(as_text=True)
    client.post("/api/calculate", json={"expression": "2+3"})
    second = client.get("/").get_data(as_text=True)
    assert first == second
    assert "{{" not in second and "{%" not in second


def test_css_desktop_rules_live_inside_media_query(client):
    css = client.get("/static/style.css").get_data(as_text=True)
    idx = css.find("@media (min-width: 768px)")
    assert idx != -1
    desktop = css[idx:]
    assert re.search(
        r"grid-template-columns\s*:\s*minmax\(300px,\s*400px\)\s+minmax\(0,\s*1fr\)", desktop
    )
    mobile = css[:idx]
    assert re.search(r"\.app\s*\{[^}]*grid-template-columns\s*:\s*minmax\(0,\s*1fr\)", mobile)


def test_css_focus_visible_outline(client):
    css = client.get("/static/style.css").get_data(as_text=True)
    assert re.search(r":focus-visible\s*\{[^}]*outline\s*:\s*3px", css)
