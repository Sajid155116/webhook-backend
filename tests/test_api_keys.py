from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.helpers import create_api_key, create_project, ingest_event
from tests.test_auth import register_owner


def test_api_key_creation_and_secret_visibility(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_api_key(client, project["id"])
    assert created["api_key"].startswith("whk_")
    listed = client.get("/api/v1/api-keys")
    assert listed.status_code == 200
    assert "api_key" not in listed.json()["items"][0]
    assert listed.json()["items"][0]["key_prefix"] == created["api_key"][:12]


def test_api_key_verification_and_revocation(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    created = create_api_key(client, project["id"])
    accepted = ingest_event(client, project["id"], created["api_key"])
    assert accepted.status_code == 202

    revoked = client.post(
        f"/api/v1/api-keys/{created['id']}/revoke",
        headers=csrf_headers(client),
    )
    assert revoked.status_code == 200
    rejected = ingest_event(client, project["id"], created["api_key"], idempotency_key="evt-2")
    assert rejected.status_code == 401


def test_api_key_project_scoping(client: TestClient) -> None:
    register_owner(client)
    first = create_project(client, "Production")
    second = create_project(client, "Staging")
    key = create_api_key(client, first["id"])
    rejected = ingest_event(client, second["id"], key["api_key"])
    assert rejected.status_code == 403
