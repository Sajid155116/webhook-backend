import json
import sys
import time
from uuid import uuid4

import httpx

BASE = "http://127.0.0.1:8000"
RECEIVER = "http://receiver:8089"


def wait_for(predicate, timeout: float, interval: float = 1.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"Timed out waiting for condition. Last value: {last}")


def main() -> None:
    suffix = uuid4().hex[:8]
    email = f"acceptance-{suffix}@example.com"
    client = httpx.Client(base_url=BASE, timeout=20.0)
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    register = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"Acceptance Org {suffix}",
            "owner_name": "Acceptance Owner",
            "email": email,
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
        },
        headers=headers,
    )
    register.raise_for_status()
    csrf = register.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    project = client.post(
        "/api/v1/projects",
        json={"name": f"Acceptance {suffix}", "environment": "production", "description": "Delivery acceptance"},
        headers=headers,
    )
    project.raise_for_status()
    project_id = project.json()["id"]
    key = client.post(
        f"/api/v1/projects/{project_id}/api-keys",
        json={"name": "Acceptance key"},
        headers=headers,
    )
    key.raise_for_status()
    api_key = key.json()["api_key"]

    endpoint = client.post(
        "/api/v1/endpoints",
        json={
            "project_id": project_id,
            "name": "Local receiver",
            "url": f"{RECEIVER}/ok",
            "url_template": f"{RECEIVER}/ok",
            "subscribed_events": ["order.created"],
            "http_method": "POST",
            "headers": [{"enabled": True, "key": "X-Demo-Source", "value": "acceptance"}],
            "body_type": "json",
            "body_template": {
                "order_id": "{{event.data.order_id}}",
                "event_id": "{{event.id}}",
                "delivery_id": "{{delivery.id}}",
                "attempt": "{{delivery.attempt_number}}",
            },
            "timeout_seconds": 20,
        },
        headers=headers,
    )
    endpoint.raise_for_status()
    endpoint_id = endpoint.json()["id"]

    httpx.get(f"{RECEIVER}/mode?value=ok", timeout=5.0).raise_for_status()
    ingest = client.post(
        f"/api/v1/projects/{project_id}/events",
        json={"event_type": "order.created", "payload": {"order_id": "ORD-ACCEPT-1", "amount": 2500}},
        headers={"Authorization": f"Bearer {api_key}", "Idempotency-Key": f"accept-success-{suffix}"},
    )
    ingest.raise_for_status()
    event_id = ingest.json()["event_id"]

    def succeeded_delivery():
        listed = client.get("/api/v1/deliveries", params={"event_id": event_id}).json()
        items = listed.get("items") or []
        if items and items[0]["status"] == "succeeded":
            return items[0]
        return None

    delivery = wait_for(succeeded_delivery, 30)
    detail = client.get(f"/api/v1/deliveries/{delivery['id']}").json()
    last = httpx.get(f"{RECEIVER}/last", timeout=5.0).json()
    body = json.loads(last["body"])
    assert body["order_id"] == "ORD-ACCEPT-1"
    assert body["event_id"] == event_id
    assert body["delivery_id"] == delivery["id"]
    assert last["headers"].get("X-Integration-Delivery-ID") == delivery["id"]
    assert last["headers"].get("X-Integration-Signature", "").startswith("v1=")
    print("SUCCESS_PATH", json.dumps({"event_id": event_id, "delivery_id": delivery["id"], "status": detail["status"]}))

    httpx.get(f"{RECEIVER}/mode?value=fail", timeout=5.0).raise_for_status()
    ingest_fail = client.post(
        f"/api/v1/projects/{project_id}/events",
        json={"event_type": "order.created", "payload": {"order_id": "ORD-ACCEPT-2"}},
        headers={"Authorization": f"Bearer {api_key}", "Idempotency-Key": f"accept-retry-{suffix}"},
    )
    ingest_fail.raise_for_status()
    retry_event_id = ingest_fail.json()["event_id"]

    def retry_scheduled():
        listed = client.get("/api/v1/deliveries", params={"event_id": retry_event_id}).json()
        items = listed.get("items") or []
        if items and items[0]["status"] == "retry_scheduled" and items[0]["attempt_count"] >= 1:
            return items[0]
        return None

    retry_delivery = wait_for(retry_scheduled, 30)
    print("RETRY_SCHEDULED", json.dumps({"delivery_id": retry_delivery["id"], "attempts": retry_delivery["attempt_count"]}))

    httpx.get(f"{RECEIVER}/mode?value=ok", timeout=5.0).raise_for_status()

    def retry_succeeded():
        listed = client.get("/api/v1/deliveries", params={"event_id": retry_event_id}).json()
        items = listed.get("items") or []
        if items and items[0]["status"] == "succeeded" and items[0]["attempt_count"] >= 2:
            return items[0]
        return None

    recovered = wait_for(retry_succeeded, 40)
    retry_detail = client.get(f"/api/v1/deliveries/{recovered['id']}").json()
    assert len(retry_detail["attempts"]) >= 2
    print("RETRY_SUCCEEDED", json.dumps({"delivery_id": recovered["id"], "attempts": recovered["attempt_count"]}))

    from app.workers.tasks import execute_delivery

    execute_delivery.delay(delivery["id"])
    execute_delivery.delay(delivery["id"])
    time.sleep(4)
    duplicate = client.get(f"/api/v1/deliveries/{delivery['id']}").json()
    assert duplicate["status"] == "succeeded"
    assert duplicate["attempt_count"] == 1
    print("DUPLICATE_SAFE", json.dumps({"attempt_count": duplicate["attempt_count"]}))

    print(
        json.dumps(
            {
                "project_id": project_id,
                "endpoint_id": endpoint_id,
                "success_event_id": event_id,
                "success_delivery_id": delivery["id"],
                "retry_event_id": retry_event_id,
                "retry_delivery_id": recovered["id"],
                "email": email,
                "password": "StrongPass123",
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ACCEPTANCE_FAILED: {exc}", file=sys.stderr)
        raise
