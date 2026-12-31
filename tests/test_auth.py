from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from app.core.config import get_settings
from fastapi.testclient import TestClient

from tests.conftest import csrf_headers

REGISTER_PAYLOAD = {
    "organization_name": "Northwind Labs",
    "owner_name": "Asha Mehta",
    "email": "asha@northwindlabs.com",
    "password": "StrongPass123",
    "confirm_password": "StrongPass123",
}


def register_owner(client: TestClient, payload: dict | None = None) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json=payload or REGISTER_PAYLOAD,
        headers=csrf_headers(client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_register_organization_success(client: TestClient) -> None:
    payload = register_owner(client)
    assert payload["user"]["email"] == "asha@northwindlabs.com"
    assert payload["user"]["role"] == "ORGANIZATION_OWNER"
    assert payload["user"]["organization"]["status"] == "ACTIVE"
    assert "password_hash" not in payload["user"]
    assert client.cookies.get("access_token")
    assert client.cookies.get("refresh_token")


def test_register_duplicate_email(client: TestClient) -> None:
    register_owner(client)
    response = client.post(
        "/api/v1/auth/register",
        json=REGISTER_PAYLOAD,
        headers=csrf_headers(client),
    )
    assert response.status_code == 409


def test_login_success(client: TestClient) -> None:
    register_owner(client)
    client.cookies.clear()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@northwindlabs.com", "password": "StrongPass123"},
        headers=csrf_headers(client),
    )
    assert response.status_code == 200
    assert response.json()["user"]["email"] == "asha@northwindlabs.com"


def test_login_invalid_credentials(client: TestClient) -> None:
    register_owner(client)
    client.cookies.clear()
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@northwindlabs.com", "password": "wrong-password"},
        headers=csrf_headers(client),
    )
    assert response.status_code == 401


def test_refresh_rotates_session(client: TestClient) -> None:
    register_owner(client)
    old_refresh = client.cookies.get("refresh_token")
    response = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
    assert response.status_code == 200
    assert client.cookies.get("refresh_token") != old_refresh

    client.cookies.set("refresh_token", old_refresh, path="/api/v1/auth")
    reused = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
    assert reused.status_code == 401


def test_logout_revokes_refresh_token(client: TestClient) -> None:
    register_owner(client)
    refresh_token = client.cookies.get("refresh_token")
    response = client.post("/api/v1/auth/logout", headers=csrf_headers(client))
    assert response.status_code == 200

    client.cookies.set("refresh_token", refresh_token, path="/api/v1/auth")
    reused = client.post("/api/v1/auth/refresh", headers=csrf_headers(client))
    assert reused.status_code == 401


def test_me_requires_authentication(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_invalid_token_rejected(client: TestClient) -> None:
    client.cookies.set("access_token", "not-a-valid-token")
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_expired_token_rejected(client: TestClient) -> None:
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "role": "ORGANIZATION_OWNER",
            "org_id": str(uuid4()),
            "type": "access",
            "exp": int((datetime.now(UTC) - timedelta(minutes=1)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    client.cookies.set("access_token", expired)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_csrf_required_for_login(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "asha@northwindlabs.com", "password": "StrongPass123"},
    )
    assert response.status_code == 403
