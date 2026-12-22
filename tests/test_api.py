import time

from fastapi.testclient import TestClient

from app.main import app

BODY = {"event_type": "USER_WELCOME", "channels": ["slack", "email"],
        "payload": {"user_id": "12345", "email": "dev@example.com",
                    "message": "Bienvenido a la plataforma"}}


def wait_sent(client, url, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        data = client.get(url).json()
        if all(c["status"] == "sent" for c in data["channels"].values()):
            return data
        time.sleep(0.05)
    raise AssertionError(data)


def test_dispatch_end_to_end():
    with TestClient(app) as c:
        r = c.post("/v1/notifications/dispatch", json=BODY)
        assert r.status_code == 202
        body = r.json()
        assert body["channels"] == ["slack", "email"]
        wait_sent(c, body["status_url"])


def test_validation_errors_return_422():
    with TestClient(app) as c:
        assert c.post("/v1/notifications/dispatch", json={**BODY, "channels": []}).status_code == 422
        r = c.post("/v1/notifications/dispatch", json={**BODY, "channels": ["fax"]})
        assert r.status_code == 422 and "fax" in str(r.json())
        r = c.post("/v1/notifications/dispatch",
                   json={**BODY, "channels": ["email"], "payload": {"message": "sin email"}})
        assert r.status_code == 422 and "email" in str(r.json())


def test_idempotency_header():
    with TestClient(app) as c:
        h = {"Idempotency-Key": "abc-1"}
        r1 = c.post("/v1/notifications/dispatch", json=BODY, headers=h)
        r2 = c.post("/v1/notifications/dispatch", json=BODY, headers=h)
        assert r1.status_code == 202 and r2.status_code == 200
        assert r1.json()["notification_id"] == r2.json()["notification_id"]


def test_unknown_notification_404():
    with TestClient(app) as c:
        assert c.get("/v1/notifications/nope").status_code == 404
