from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from monitor.checks import CheckResult
from monitor.config import AppConfig, WebConfig
from monitor.web import create_app

PASSWORD = "s3cret-pw"


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    monkeypatch.setenv("MONITOR_PASSWORD", PASSWORD)
    monkeypatch.setenv("MONITOR_SECRET_KEY", "test-signing-key")

    snapshot = (
        time.time(),
        [
            CheckResult("host.cpu", True, "CPU usage", "12.0% observed, threshold 90.0%"),
            CheckResult("docker.container.nginx", False, "Container nginx", "status=exited"),
        ],
    )
    config = AppConfig(server_name="prod", web=WebConfig(cookie_secure=False))
    app = create_app(config, status_provider=lambda: snapshot)
    return TestClient(app)


def test_status_requires_auth(client: TestClient) -> None:
    assert client.get("/api/status").status_code == 401


def test_wrong_password_rejected(client: TestClient) -> None:
    res = client.post("/api/login", json={"password": "nope"})
    assert res.status_code == 401
    assert client.get("/api/status").status_code == 401


def test_login_then_status(client: TestClient) -> None:
    res = client.post("/api/login", json={"password": PASSWORD})
    assert res.status_code == 200

    status = client.get("/api/status")
    assert status.status_code == 200
    body = status.json()
    assert body["server_name"] == "prod"
    assert body["summary"] == {"ok": 1, "fail": 1, "total": 2}
    nginx = [c for c in body["checks"] if c["key"] == "docker.container.nginx"][0]
    assert nginx["ok"] is False
    assert nginx["group"] == "docker"


def test_logout_clears_session(client: TestClient) -> None:
    client.post("/api/login", json={"password": PASSWORD})
    assert client.get("/api/status").status_code == 200
    client.post("/api/logout")
    assert client.get("/api/status").status_code == 401


def test_login_rate_limited(client: TestClient) -> None:
    for _ in range(5):
        assert client.post("/api/login", json={"password": "wrong"}).status_code == 401
    # 6th attempt within the window is blocked even though the password is now correct.
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 429


def test_security_headers_present(client: TestClient) -> None:
    res = client.get("/")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in res.headers["Content-Security-Policy"]


def test_missing_password_fails_closed(monkeypatch) -> None:
    monkeypatch.delenv("MONITOR_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        create_app(AppConfig(), status_provider=lambda: None)
