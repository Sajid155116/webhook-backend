from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.helpers import create_endpoint, create_project
from tests.test_auth import register_owner


def test_endpoint_creation_hides_secret_afterwards(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_endpoint(client, project["id"])
    assert created["signing_secret"].startswith("whsec_")
    detail = client.get(f"/api/v1/endpoints/{created['id']}")
    assert detail.status_code == 200
    assert "signing_secret" not in detail.json()
    listed = client.get("/api/v1/endpoints")
    assert "signing_secret" not in listed.json()["items"][0]


def test_endpoint_update_and_status(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_endpoint(client, project["id"])
    updated = client.patch(
        f"/api/v1/endpoints/{created['id']}",
        json={"name": "Payments", "subscribed_events": ["payment.failed"]},
        headers=csrf_headers(client),
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Payments"
    disabled = client.post(
        f"/api/v1/endpoints/{created['id']}/disable",
        headers=csrf_headers(client),
    )
    assert disabled.json()["status"] == "disabled"
    enabled = client.post(
        f"/api/v1/endpoints/{created['id']}/enable",
        headers=csrf_headers(client),
    )
    assert enabled.json()["status"] == "active"


def test_endpoint_cross_organization_access(client: TestClient) -> None:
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
    hidden = client.get(f"/api/v1/endpoints/{created['id']}")
    assert hidden.status_code == 404
