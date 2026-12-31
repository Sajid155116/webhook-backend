from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.test_auth import register_owner


def create_project(client: TestClient, name: str = "Production") -> dict:
    response = client.post(
        "/api/v1/projects",
        json={"name": name, "environment": "production", "description": "Live traffic"},
        headers=csrf_headers(client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_endpoint(client: TestClient, project_id: str, name: str = "Orders") -> dict:
    response = client.post(
        "/api/v1/endpoints",
        json={
            "project_id": project_id,
            "name": name,
            "url": "https://example.com/webhooks/orders",
            "subscribed_events": ["order.created", "payment.success"],
        },
        headers=csrf_headers(client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_api_key(client: TestClient, project_id: str, name: str = "Production API Key") -> dict:
    response = client.post(
        f"/api/v1/projects/{project_id}/api-keys",
        json={"name": name},
        headers=csrf_headers(client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def ingest_event(
    client: TestClient,
    project_id: str,
    api_key: str,
    *,
    idempotency_key: str = "evt-1",
    event_type: str = "order.created",
    payload: dict | None = None,
) -> object:
    return client.post(
        f"/api/v1/projects/{project_id}/events",
        json={"event_type": event_type, "payload": payload or {"order_id": "ORD-1001", "amount": 2500}},
        headers={
            "Authorization": f"Bearer {api_key}",
            "Idempotency-Key": idempotency_key,
        },
    )


def setup_owner_project(client: TestClient) -> tuple[dict, dict, dict]:
    register_owner(client)
    project = create_project(client)
    key = create_api_key(client, project["id"])
    return project, key, {"project": project, "key": key}
