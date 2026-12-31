from app.core.config import get_settings
from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.helpers import create_endpoint, create_project
from tests.test_auth import register_owner


def test_endpoint_create_returns_request_config(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_endpoint(client, project["id"])
    assert created["http_method"] == "POST"
    assert created["url_template"] == "https://example.com/webhooks/orders"
    assert created["config_version"] == 1
    assert created["timeout_seconds"] == 10
    assert created["follow_redirects"] is False
    assert "signing_secret" in created


def test_secret_headers_are_masked_and_version_increments(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = client.post(
        "/api/v1/endpoints",
        json={
            "project_id": project["id"],
            "name": "Orders",
            "url": "https://example.com/webhooks/orders",
            "http_method": "POST",
            "headers": [
                {
                    "enabled": True,
                    "key": "X-Api-Key",
                    "value": "super-secret",
                    "sensitive": True,
                }
            ],
            "auth_type": "bearer",
            "auth_config": {"token": "customer-token"},
            "body_type": "json",
            "body_template": {"reference": "{{event.data.order_id}}"},
        },
        headers=csrf_headers(client),
    )
    assert created.status_code == 201, created.text
    endpoint_id = created.json()["id"]
    detail = client.get(f"/api/v1/endpoints/{endpoint_id}").json()
    assert detail["headers"][0]["value"] == "********"
    assert "super-secret" not in str(detail)
    assert detail["auth_config"]["token"] == "********"
    assert "customer-token" not in str(detail)

    updated = client.patch(
        f"/api/v1/endpoints/{endpoint_id}",
        json={"url_template": "https://example.com/webhooks/orders/{{event.data.order_id}}"},
        headers=csrf_headers(client),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["config_version"] == 2
    preserved = client.get(f"/api/v1/endpoints/{endpoint_id}").json()
    assert preserved["auth_config"]["token_configured"] is True


def test_rejects_localhost_and_header_injection(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("DELIVERY_ALLOW_PRIVATE_DESTINATIONS", "false")
    get_settings.cache_clear()
    register_owner(client)
    project = create_project(client)
    local = client.post(
        "/api/v1/endpoints",
        json={"project_id": project["id"], "name": "Local", "url": "http://127.0.0.1/hooks"},
        headers=csrf_headers(client),
    )
    get_settings.cache_clear()
    assert local.status_code == 422
    injected = client.post(
        "/api/v1/endpoints",
        json={
            "project_id": project["id"],
            "name": "Injected",
            "url": "https://example.com/hooks",
            "headers": [{"enabled": True, "key": "X-Test", "value": "ok\r\nX-Evil: 1"}],
        },
        headers=csrf_headers(client),
    )
    assert injected.status_code == 422


def test_parse_curl_preview_and_validate(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    parsed = client.post(
        f"/api/v1/projects/{project['id']}/endpoints/parse-curl",
        json={
            "command": (
                "curl --request POST 'https://example.com/orders?source=webhook' "
                "--header 'Content-Type: application/json' "
                "--data '{\"order_id\":\"ORD-1001\"}'"
            )
        },
        headers=csrf_headers(client),
    )
    assert parsed.status_code == 200, parsed.text
    assert parsed.json()["http_method"] == "POST"
    assert parsed.json()["query_params"][0]["key"] == "source"

    preview = client.post(
        f"/api/v1/projects/{project['id']}/endpoints/preview",
        json={
            "config": {
                "url_template": "https://example.com/orders/{{event.data.order_id}}",
                "http_method": "POST",
                "query_params": [{"enabled": True, "key": "source", "value": "webhook"}],
                "headers": [{"enabled": True, "key": "X-Event-Type", "value": "{{event.type}}"}],
                "body_type": "json",
                "body_template": {
                    "reference": "{{event.data.order_id}}",
                    "amount": "{{event.data.amount}}",
                },
                "auth_type": "none",
                "timeout_seconds": 10,
                "follow_redirects": False,
            },
            "event": {
                "id": "evt_123",
                "type": "order.created",
                "timestamp": "2026-12-30T10:00:00Z",
                "data": {"order_id": "ORD-1001", "amount": 500},
            },
        },
        headers=csrf_headers(client),
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["url"].startswith("https://example.com/orders/ORD-1001")
    assert body["body"]["amount"] == 500
    assert body["headers"][0]["value"] == "order.created"

    invalid = client.post(
        f"/api/v1/projects/{project['id']}/endpoints/validate",
        json={"config": {"url_template": "ftp://example.com/orders", "http_method": "POST"}},
        headers=csrf_headers(client),
    )
    assert invalid.status_code == 422


def test_builder_cross_organization_preview_isolation(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_endpoint(client, project["id"])
    client.cookies.clear()
    register_owner(
        client,
        {
            "organization_name": "Other Org",
            "owner_name": "Rahul Shah",
            "email": "rahul@otherorg.com",
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
        },
    )
    other_project = create_project(client, "Staging")
    preview = client.post(
        f"/api/v1/projects/{other_project['id']}/endpoints/preview",
        json={"endpoint_id": created["id"]},
        headers=csrf_headers(client),
    )
    assert preview.status_code == 404
