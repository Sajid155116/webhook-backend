from concurrent.futures import ThreadPoolExecutor

import httpx
from app.database.session import AsyncSessionLocal, engine
from app.modules.events.models import Event
from app.modules.outbox.models import OutboxEvent
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import csrf_headers
from tests.helpers import ingest_event, setup_owner_project
from tests.test_auth import register_owner
from tests.test_authorization import create_admin, login


def test_successful_event_ingestion(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    response = ingest_event(client, project["id"], key["api_key"])
    assert response.status_code == 202
    body = response.json()
    assert body["event_type"] == "order.created"
    assert body["status"] in {"pending", "processing", "delivered"}

    listed = client.get(f"/api/v1/projects/{project['id']}/events")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    detail = client.get(f"/api/v1/projects/{project['id']}/events/{body['event_id']}")
    assert detail.status_code == 200
    assert detail.json()["payload"]["order_id"] == "ORD-1001"


def test_invalid_api_key_rejected(client: TestClient) -> None:
    project, _, _ = setup_owner_project(client)
    response = ingest_event(client, project["id"], "whk_invalid")
    assert response.status_code == 401


def test_duplicate_idempotency_key_returns_original(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    first = ingest_event(client, project["id"], key["api_key"], idempotency_key="same-key")
    second = ingest_event(client, project["id"], key["api_key"], idempotency_key="same-key")
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["event_id"] == second.json()["event_id"]
    listed = client.get("/api/v1/events")
    assert listed.json()["total"] == 1


def test_idempotency_key_conflict_on_different_payload(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    first = ingest_event(client, project["id"], key["api_key"], idempotency_key="same-key")
    conflict = ingest_event(
        client,
        project["id"],
        key["api_key"],
        idempotency_key="same-key",
        payload={"order_id": "ORD-9999"},
    )
    assert first.status_code == 202
    assert conflict.status_code == 409


def test_archived_project_rejects_events(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    archived = client.post(f"/api/v1/projects/{project['id']}/archive", headers=csrf_headers(client))
    assert archived.status_code == 200
    rejected = ingest_event(client, project["id"], key["api_key"])
    assert rejected.status_code == 403


def test_suspended_organization_rejects_events(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    organization_id = client.get("/api/v1/auth/me").json()["organization"]["id"]
    create_admin()
    login(client, "admin@platform.example.com", "AdminPass123")
    suspended = client.patch(
        f"/api/v1/admin/organizations/{organization_id}/status",
        json={"status": "SUSPENDED"},
        headers=csrf_headers(client),
    )
    assert suspended.status_code == 200
    rejected = ingest_event(client, project["id"], key["api_key"])
    assert rejected.status_code == 403


def test_event_and_outbox_atomicity(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    response = ingest_event(client, project["id"], key["api_key"])
    event_id = response.json()["event_id"]

    async def _counts() -> tuple[int, int]:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            events = int((await session.execute(select(func.count()).select_from(Event))).scalar_one())
            outbox = int(
                (
                    await session.execute(
                        select(func.count()).select_from(OutboxEvent).where(OutboxEvent.event_id == event_id)
                    )
                ).scalar_one()
            )
        await engine.dispose()
        return events, outbox

    import asyncio

    events, outbox = asyncio.run(_counts())
    assert events == 1
    assert outbox == 0


def test_cross_organization_event_access(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    created = ingest_event(client, project["id"], key["api_key"]).json()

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
    hidden = client.get(f"/api/v1/events/{created['event_id']}")
    assert hidden.status_code == 404
    listed = client.get("/api/v1/events")
    assert listed.json()["total"] == 0


def test_concurrent_duplicate_submissions(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)

    def _submit() -> tuple[int, str]:
        response = httpx.post(
            f"http://127.0.0.1:8000/api/v1/projects/{project['id']}/events",
            json={"event_type": "order.created", "payload": {"order_id": "ORD-1001", "amount": 2500}},
            headers={
                "Authorization": f"Bearer {key['api_key']}",
                "Idempotency-Key": "concurrent-key",
            },
            timeout=10,
        )
        return response.status_code, response.json().get("event_id", "")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: _submit(), range(8)))

    assert all(status == 202 for status, _ in results)
    event_ids = {event_id for _, event_id in results}
    assert len(event_ids) == 1
    listed = client.get("/api/v1/events")
    assert listed.json()["total"] == 1
