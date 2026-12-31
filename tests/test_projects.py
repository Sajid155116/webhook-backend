from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.helpers import create_project
from tests.test_auth import register_owner


def test_project_creation(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    assert project["name"] == "Production"
    assert project["status"] == "active"
    listed = client.get("/api/v1/projects")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_project_isolation(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)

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
    hidden = client.get(f"/api/v1/projects/{project['id']}")
    assert hidden.status_code == 404
    listed = client.get("/api/v1/projects")
    assert listed.json()["total"] == 0


def test_project_archival(client: TestClient) -> None:
    register_owner(client)
    project = create_project(client)
    archived = client.post(
        f"/api/v1/projects/{project['id']}/archive",
        headers=csrf_headers(client),
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
