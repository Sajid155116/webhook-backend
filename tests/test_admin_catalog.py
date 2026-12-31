from fastapi.testclient import TestClient

from tests.helpers import ingest_event, setup_owner_project
from tests.test_authorization import create_admin, login


def test_admin_can_inspect_projects_and_events(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    ingest_event(client, project["id"], key["api_key"])

    create_admin()
    login(client, "admin@platform.example.com", "AdminPass123")
    dashboard = client.get("/api/v1/admin/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["total_projects"] == 1
    assert dashboard.json()["total_webhook_events"] == 1
    assert dashboard.json()["events_by_status"]["delivered"] == 1

    projects = client.get("/api/v1/admin/projects")
    events = client.get("/api/v1/admin/events")
    assert projects.status_code == 200
    assert events.status_code == 200
    assert projects.json()["total"] == 1
    assert projects.json()["items"][0]["organization_name"] == "Northwind Labs"
    assert events.json()["total"] == 1
    assert events.json()["items"][0]["organization_name"] == "Northwind Labs"
    assert "signing_secret" not in str(projects.json())
    assert "api_key" not in str(events.json())
