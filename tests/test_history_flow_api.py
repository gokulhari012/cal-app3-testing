"""Integration checks of the backend contract the history panel relies on (REQ-005)."""
from __future__ import annotations


def _calc(client, expr):
    return client.post("/api/calculate", json={"expression": expr})


def test_history_newest_first_and_errors_not_saved(client):
    assert _calc(client, "6×7").status_code == 200
    assert _calc(client, "8÷0").status_code == 400
    assert _calc(client, "5+").status_code == 400
    assert _calc(client, "1+1").status_code == 200
    items = client.get("/api/history").get_json()
    assert [(i["expression"], i["result"]) for i in items] == [("1+1", "2"), ("6×7", "42")]


def test_clear_then_history_empty_then_new_entry(client):
    _calc(client, "2+3")
    resp = client.delete("/api/history")
    assert resp.status_code == 200
    assert resp.get_json() == {"success": True}
    assert client.get("/api/history").get_json() == []
    _calc(client, "4+4")
    items = client.get("/api/history").get_json()
    assert [(i["expression"], i["result"]) for i in items] == [("4+4", "8")]


def test_history_capped_at_50(client):
    for i in range(55):
        assert _calc(client, "%d+0" % i).status_code == 200
    items = client.get("/api/history").get_json()
    assert len(items) == 50
    assert items[0]["expression"] == "54+0"
    assert items[-1]["expression"] == "5+0"


def test_history_items_have_string_fields_for_rendering(client):
    _calc(client, "  9-4  ")
    item = client.get("/api/history").get_json()[0]
    assert isinstance(item["expression"], str) and isinstance(item["result"], str)
    assert item["expression"] == "9-4"
    assert item["result"] == "5"
