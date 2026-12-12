import pytest

import alerts
import checker
from app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "test.db"), start_scheduler=False, allow_private=True)
    return app, app.test_client()


@pytest.fixture
def sent_alerts(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "notify", lambda msg: sent.append(msg))
    return sent


def add(client, **overrides):
    body = {"name": "Site", "url": "https://example.com"} | overrides
    return client.post("/api/monitors", json=body)


def set_results(monkeypatch, results):
    calls = iter(results)

    def fake(url, timeout=10):
        code, err = next(calls)
        return code, 12.5, err

    monkeypatch.setattr(checker, "check_url", fake)


# ---------- CRUD + validation ----------

def test_create_and_list(client):
    _, c = client
    r = add(c, name="Portfolio", interval_seconds=30)
    assert r.status_code == 201
    assert r.get_json()["data"]["status"] == "unknown"
    listing = c.get("/api/monitors").get_json()["data"]
    assert len(listing) == 1 and listing[0]["name"] == "Portfolio"


@pytest.mark.parametrize("body", [
    {"name": "", "url": "https://example.com"},
    {"name": "x", "url": "ftp://example.com"},
    {"name": "x", "url": "not a url"},
    {"name": "x", "url": "https://example.com", "interval_seconds": 1},
    {"name": "x", "url": "https://example.com", "interval_seconds": "60"},
    {"name": "x", "url": "https://example.com", "expected_status": 999},
])
def test_validation_errors(client, body):
    _, c = client
    r = c.post("/api/monitors", json=body)
    assert r.status_code == 400
    assert r.get_json()["success"] is False


def test_malformed_json(client):
    _, c = client
    r = c.post("/api/monitors", data="{bad", content_type="application/json")
    assert r.status_code == 400


def test_private_hosts_blocked_by_default(tmp_path):
    app = create_app(db_path=str(tmp_path / "p.db"), start_scheduler=False, allow_private=False)
    c = app.test_client()
    for url in ["http://127.0.0.1:8000", "http://192.168.1.10", "http://localhost"]:
        r = c.post("/api/monitors", json={"name": "x", "url": url})
        assert r.status_code == 400, url


def test_delete_and_not_found(client):
    _, c = client
    mid = add(c).get_json()["data"]["id"]
    assert c.delete(f"/api/monitors/{mid}").status_code == 200
    assert c.delete(f"/api/monitors/{mid}").status_code == 404
    assert c.get(f"/api/monitors/{mid}/checks").status_code == 404


def test_unknown_route_returns_json_404(client):
    _, c = client
    r = c.get("/nope")
    assert r.status_code == 404 and r.get_json()["success"] is False


# ---------- checking logic ----------

def test_successful_check_marks_up(client, monkeypatch, sent_alerts):
    _, c = client
    mid = add(c).get_json()["data"]["id"]
    set_results(monkeypatch, [(200, None)])
    r = c.post(f"/api/monitors/{mid}/check").get_json()["data"]
    assert r["ok"] is True and r["status"] == "up"
    assert sent_alerts == []


def test_wrong_status_code_counts_as_failure(client, monkeypatch, sent_alerts):
    _, c = client
    mid = add(c, expected_status=200).get_json()["data"]["id"]
    set_results(monkeypatch, [(500, None)])
    r = c.post(f"/api/monitors/{mid}/check").get_json()["data"]
    assert r["ok"] is False and "Expected 200" in r["error"]


def test_down_only_after_threshold_and_alerts_once(client, monkeypatch, sent_alerts):
    _, c = client
    mid = add(c).get_json()["data"]["id"]
    set_results(monkeypatch, [(200, None), (None, "ConnectTimeout"), (None, "ConnectTimeout"),
                              (None, "ConnectTimeout"), (200, None)])
    statuses = [c.post(f"/api/monitors/{mid}/check").get_json()["data"]["status"] for _ in range(5)]
    # up -> still up after 1 failure -> down at 2nd failure -> stays down -> recovers
    assert statuses == ["up", "up", "down", "down", "up"]
    assert len(sent_alerts) == 2
    assert sent_alerts[0].startswith("DOWN") and sent_alerts[1].startswith("RECOVERED")


def test_stats_and_history(client, monkeypatch, sent_alerts):
    _, c = client
    mid = add(c).get_json()["data"]["id"]
    set_results(monkeypatch, [(200, None), (200, None), (None, "ReadTimeout"), (200, None)])
    for _ in range(4):
        c.post(f"/api/monitors/{mid}/check")
    m = c.get("/api/monitors").get_json()["data"][0]
    assert m["uptime_24h"] == 75.0
    assert m["recent"] == [True, True, False, True]
    checks = c.get(f"/api/monitors/{mid}/checks?limit=2").get_json()["data"]
    assert len(checks) == 2 and checks[0]["ok"] is True


def test_dashboard_and_health(client):
    _, c = client
    assert c.get("/health").get_json() == {"status": "ok"}
    assert b"PingPulse" in c.get("/").data
