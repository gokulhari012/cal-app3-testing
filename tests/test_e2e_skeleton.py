"""Browser smoke tests for the skeleton page (run by the orchestrator with --base-url)."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def test_home_page_loads_with_title_and_heading(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    response = page.goto("/")
    assert response is not None and response.status == 200
    sync_api.expect(page).to_have_title("Student Calculator")
    sync_api.expect(page.get_by_role("heading", name="Student Calculator")).to_be_visible()
    sync_api.expect(page.get_by_role("region", name="Student Calculator")).to_be_visible()
    assert errors == []


def test_page_survives_reload(page):
    sync_api = pytest.importorskip("playwright.sync_api")
    page.goto("/")
    page.reload()
    sync_api.expect(page.get_by_role("heading", name="Student Calculator")).to_be_visible()


def test_health_endpoint_via_browser(page):
    response = page.goto("/health")
    assert response is not None and response.status == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_unknown_page_shows_404(page):
    response = page.goto("/definitely-not-here")
    assert response is not None and response.status == 404
