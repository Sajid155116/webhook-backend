import sys
import time
from uuid import uuid4

import httpx

BASE = "http://127.0.0.1:8000"
RECEIVER = "http://receiver:8089"


def wait_for(predicate, timeout: float, interval: float = 0.5):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"Timed out waiting for condition. Last value: {last}")


def login(email: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=BASE, timeout=20.0)
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": csrf},
    )
    response.raise_for_status()
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


def start(email: str, password: str, project_id: str) -> None:
    client = login(email, password)
    key = client.post(
        f"/api/v1/projects/{project_id}/api-keys",
        json={"name": f"Restart key {uuid4().hex[:6]}"},
    )
    key.raise_for_status()
    httpx.get(f"{RECEIVER}/mode?value=slow", timeout=5.0).raise_for_status()
    ingest = client.post(
        f"/api/v1/projects/{project_id}/events",
        json={"event_type": "order.created", "payload": {"order_id": "ORD-RESTART"}},
        headers={
            "Authorization": f"Bearer {key.json()['api_key']}",
            "Idempotency-Key": f"accept-restart-{uuid4().hex[:8]}",
        },
    )
    ingest.raise_for_status()
    event_id = ingest.json()["event_id"]

    def processing():
        listed = client.get("/api/v1/deliveries", params={"event_id": event_id}).json()
        items = listed.get("items") or []
        if items and items[0]["status"] == "processing":
            return items[0]
        return None

    delivery = wait_for(processing, 20)
    print(delivery["id"])


def finish(email: str, password: str, delivery_id: str) -> None:
    client = login(email, password)

    def succeeded():
        detail = client.get(f"/api/v1/deliveries/{delivery_id}").json()
        if detail.get("status") == "succeeded":
            return detail
        return None

    detail = wait_for(succeeded, 150, 2.0)
    httpx.get(f"{RECEIVER}/mode?value=ok", timeout=5.0).raise_for_status()
    print({"status": detail["status"], "attempt_count": detail["attempt_count"]})


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "start":
        start(sys.argv[2], sys.argv[3], sys.argv[4])
    elif command == "finish":
        finish(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        raise SystemExit("usage: start|finish")
