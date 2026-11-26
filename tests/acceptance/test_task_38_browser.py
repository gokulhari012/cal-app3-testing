"""Browser acceptance tests for task #38 against the running staging server."""
from __future__ import annotations

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.acceptance]


def test_browser_home_page_loads_without_console_errors(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    page_errors = []
    console_errors = []
    failed = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("requestfailed", lambda r: failed.append(r.url))
    response = page.goto("/")
    assert response is not None and response.status == 200
    sync_api.expect(page).to_have_title("Student Calculator")
    sync_api.expect(page.get_by_role("heading", name="Student Calculator")).to_be_visible()
    page.reload()
    sync_api.expect(page.get_by_role("heading", name="Student Calculator")).to_be_visible()
    assert page_errors == []
    assert console_errors == []
    assert failed == []


def test_browser_health_and_api_errors_are_json(page):
    resp = page.goto("/health")
    assert resp is not None and resp.status == 200
    assert resp.json() == {"status": "ok", "database": "ok"}
    resp = page.goto("/api/nope")
    assert resp is not None and resp.status == 404
    assert resp.json() == {"error": "Not Found"}
