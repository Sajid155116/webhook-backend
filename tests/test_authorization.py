import asyncio

from app.database.session import AsyncSessionLocal, engine
from app.modules.authentication.service import AuthService
from fastapi.testclient import TestClient

from tests.conftest import csrf_headers
from tests.test_auth import register_owner


async def _create_admin() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as session:
        await AuthService(session).create_platform_admin(
            email="admin@platform.example.com",
            password="AdminPass123",
            full_name="Platform Admin",
        )
    await engine.dispose()


def create_admin() -> None:
    asyncio.run(_create_admin())


def login(client: TestClient, email: str, password: str) -> None:
    client.cookies.clear()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers=csrf_headers(client),
    )
    assert response.status_code == 200, response.text


def test_admin_only_api_access(client: TestClient) -> None:
    register_owner(client)
    forbidden = client.get("/api/v1/admin/dashboard")
    assert forbidden.status_code == 403

    create_admin()
    login(client, "admin@platform.example.com", "AdminPass123")
    allowed = client.get("/api/v1/admin/dashboard")
    assert allowed.status_code == 200
    assert allowed.json()["total_webhook_events"] == 0
    assert allowed.json()["delivery_success_rate_available"] is False


def test_organization_isolation(client: TestClient) -> None:
    first = register_owner(client)
    first_org_id = first["user"]["organization"]["id"]

    client.cookies.clear()
    second = register_owner(
        client,
        {
            "organization_name": "Other Org",
            "owner_name": "Rahul Shah",
            "email": "rahul@otherorg.com",
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
        },
    )
    own = client.get("/api/v1/organizations/me")
    assert own.status_code == 200
    assert own.json()["id"] == second["user"]["organization"]["id"]
    assert own.json()["id"] != first_org_id

    create_admin()
    login(client, "admin@platform.example.com", "AdminPass123")
    admin_view = client.get(f"/api/v1/admin/organizations/{first_org_id}")
    assert admin_view.status_code == 200

    login(client, "rahul@otherorg.com", "StrongPass123")
    blocked = client.get(f"/api/v1/admin/organizations/{first_org_id}")
    assert blocked.status_code == 403


def test_suspended_organization_access(client: TestClient) -> None:
    registered = register_owner(client)
    organization_id = registered["user"]["organization"]["id"]

    create_admin()
    login(client, "admin@platform.example.com", "AdminPass123")
    suspended = client.patch(
        f"/api/v1/admin/organizations/{organization_id}/status",
        json={"status": "SUSPENDED"},
        headers=csrf_headers(client),
    )
    assert suspended.status_code == 200
    assert suspended.json()["status"] == "SUSPENDED"

    client.cookies.clear()
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@northwindlabs.com", "password": "StrongPass123"},
        headers=csrf_headers(client),
    )
    assert login_response.status_code == 403

    login(client, "admin@platform.example.com", "AdminPass123")
    reactivated = client.patch(
        f"/api/v1/admin/organizations/{organization_id}/status",
        json={"status": "ACTIVE"},
        headers=csrf_headers(client),
    )
    assert reactivated.status_code == 200
    login(client, "asha@northwindlabs.com", "StrongPass123")
    stats = client.get("/api/v1/organizations/me/stats")
    assert stats.status_code == 200
    assert stats.json()["project_count"] == 0
