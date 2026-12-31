import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.config import get_settings
from app.core.destinations import DestinationValidationError, validate_resolved_destination
from app.core.http_client import HttpExecutionResult
from app.database.session import AsyncSessionLocal, engine
from app.modules.deliveries.models import Delivery, DeliveryStatus
from app.modules.deliveries.publisher import dispatch_due_retries, publish_outbox_batch, recover_stale_deliveries
from app.modules.deliveries.signing import sign_payload, verify_signature
from app.modules.deliveries.worker import DeliveryWorker
from app.modules.outbox.models import OutboxEvent
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import csrf_headers
from tests.helpers import create_endpoint, ingest_event, setup_owner_project
from tests.test_auth import register_owner


def _setup_with_endpoint(
    client: TestClient,
    url: str = "https://example.com/webhooks/orders",
) -> tuple[dict, dict, dict]:
    project, key, _ = setup_owner_project(client)
    endpoint = create_endpoint(client, project["id"])
    if url != endpoint["url"]:
        updated = client.patch(
            f"/api/v1/endpoints/{endpoint['id']}",
            json={"url": url, "url_template": url},
            headers=csrf_headers(client),
        )
        assert updated.status_code == 200, updated.text
        endpoint = updated.json()
    return project, key, endpoint


def test_event_creates_deliveries_for_matching_endpoints(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    first = create_endpoint(client, project["id"], "Payments")
    second = create_endpoint(client, project["id"], "Billing")
    response = ingest_event(client, project["id"], key["api_key"])
    assert response.status_code == 202
    listed = client.get(f"/api/v1/projects/{project['id']}/deliveries")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2
    endpoint_ids = {item["endpoint_id"] for item in listed.json()["items"]}
    assert endpoint_ids == {first["id"], second["id"]}


def test_disabled_and_unsubscribed_endpoints_are_skipped(client: TestClient) -> None:
    project, key, _ = setup_owner_project(client)
    active = create_endpoint(client, project["id"], "Active")
    disabled = create_endpoint(client, project["id"], "Disabled")
    client.post(f"/api/v1/endpoints/{disabled['id']}/disable", headers=csrf_headers(client))
    other = client.post(
        "/api/v1/endpoints",
        json={
            "project_id": project["id"],
            "name": "Payments",
            "url": "https://example.com/webhooks/payments",
            "subscribed_events": ["payment.success"],
        },
        headers=csrf_headers(client),
    )
    assert other.status_code == 201
    ingest_event(client, project["id"], key["api_key"])
    listed = client.get("/api/v1/deliveries")
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["endpoint_id"] == active["id"]


def test_duplicate_event_does_not_create_duplicate_deliveries(client: TestClient) -> None:
    project, key, endpoint = _setup_with_endpoint(client)
    first = ingest_event(client, project["id"], key["api_key"], idempotency_key="same")
    second = ingest_event(client, project["id"], key["api_key"], idempotency_key="same")
    assert first.json()["event_id"] == second.json()["event_id"]
    listed = client.get("/api/v1/deliveries")
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["endpoint_id"] == endpoint["id"]


def test_delivery_and_outbox_created_atomically(client: TestClient) -> None:
    project, key, _ = _setup_with_endpoint(client)
    event_id = ingest_event(client, project["id"], key["api_key"]).json()["event_id"]

    async def _counts() -> tuple[int, int]:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            deliveries = int((await session.execute(select(func.count()).select_from(Delivery))).scalar_one())
            outbox = int(
                (
                    await session.execute(
                        select(func.count()).select_from(OutboxEvent).where(OutboxEvent.event_id == event_id)
                    )
                ).scalar_one()
            )
        await engine.dispose()
        return deliveries, outbox

    deliveries, outbox = asyncio.run(_counts())
    assert deliveries == 1
    assert outbox == 1


def test_hmac_signature_and_replay_window() -> None:
    body = b'{"ok":true}'
    signature = sign_payload(secret="whsec_test", timestamp="1700000000", delivery_id="del_1", body=body)
    assert signature.startswith("v1=")
    assert verify_signature(
        secret="whsec_test",
        timestamp="1700000000",
        delivery_id="del_1",
        body=body,
        signature=signature,
        now=1700000000,
    )
    assert not verify_signature(
        secret="whsec_test",
        timestamp="1700000000",
        delivery_id="del_1",
        body=body,
        signature=signature,
        now=1700001000,
    )


def test_ssrf_rejects_loopback(monkeypatch) -> None:
    monkeypatch.setenv("DELIVERY_ALLOW_PRIVATE_DESTINATIONS", "false")
    get_settings.cache_clear()
    try:
        validate_resolved_destination("http://127.0.0.1/hooks")
        raise AssertionError("loopback destination should be rejected")
    except DestinationValidationError:
        pass
    finally:
        get_settings.cache_clear()


def _run_worker(delivery_id: str, monkeypatch, result: HttpExecutionResult) -> None:
    monkeypatch.setattr("app.modules.deliveries.worker.execute_http_request", lambda **kwargs: result)

    async def _run() -> None:
        await engine.dispose()
        await DeliveryWorker().run(UUID(delivery_id))
        await engine.dispose()

    asyncio.run(_run())


def test_worker_success_retry_and_permanent_failure(client: TestClient, monkeypatch) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"], idempotency_key="success")
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]
    _run_worker(
        delivery_id,
        monkeypatch,
        HttpExecutionResult(200, {"content-type": "application/json"}, '{"ok":true}', transmitted=True),
    )
    detail = client.get(f"/api/v1/deliveries/{delivery_id}").json()
    assert detail["status"] == "succeeded"
    assert detail["attempts"][0]["response_status_code"] == 200
    headers = detail["attempts"][0]["request_headers"]
    assert headers.get("X-Integration-Signature") == "********"

    ingest_event(client, project["id"], key["api_key"], idempotency_key="retry")
    retry_id = [item["id"] for item in client.get("/api/v1/deliveries").json()["items"] if item["id"] != delivery_id][0]
    _run_worker(retry_id, monkeypatch, HttpExecutionResult(500, {}, "nope", transmitted=True))
    retry_detail = client.get(f"/api/v1/deliveries/{retry_id}").json()
    assert retry_detail["status"] == "retry_scheduled"
    assert retry_detail["next_retry_at"] is not None

    ingest_event(client, project["id"], key["api_key"], idempotency_key="fail")
    fail_id = [
        item["id"]
        for item in client.get("/api/v1/deliveries").json()["items"]
        if item["id"] not in {delivery_id, retry_id}
    ][0]
    _run_worker(fail_id, monkeypatch, HttpExecutionResult(400, {}, "bad", transmitted=True))
    assert client.get(f"/api/v1/deliveries/{fail_id}").json()["status"] == "failed"


def test_timeout_is_unknown_and_duplicate_task_is_safe(client: TestClient, monkeypatch) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]
    _run_worker(
        delivery_id,
        monkeypatch,
        HttpExecutionResult(None, {}, None, "read_timeout", "timed out", True),
    )
    detail = client.get(f"/api/v1/deliveries/{delivery_id}").json()
    assert detail["status"] == "unknown"
    _run_worker(
        delivery_id,
        monkeypatch,
        HttpExecutionResult(200, {}, "ok", transmitted=True),
    )
    again = client.get(f"/api/v1/deliveries/{delivery_id}").json()
    assert again["status"] == "unknown"
    assert again["attempt_count"] == 1


def test_retry_after_header_and_max_attempts(client: TestClient, monkeypatch) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]
    _run_worker(
        delivery_id,
        monkeypatch,
        HttpExecutionResult(429, {"retry-after": "7"}, "slow", transmitted=True),
    )
    detail = client.get(f"/api/v1/deliveries/{delivery_id}").json()
    assert detail["status"] == "retry_scheduled"

    async def _force_attempts() -> None:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            delivery = await session.get(Delivery, UUID(delivery_id))
            assert delivery is not None
            delivery.attempt_count = 4
            delivery.status = DeliveryStatus.QUEUED
            await session.commit()
        await engine.dispose()

    asyncio.run(_force_attempts())
    _run_worker(delivery_id, monkeypatch, HttpExecutionResult(500, {}, "still failing", transmitted=True))
    assert client.get(f"/api/v1/deliveries/{delivery_id}").json()["status"] == "failed"


def test_manual_retry_replay_cancel_and_tenant_isolation(client: TestClient, monkeypatch) -> None:
    project, key, endpoint = _setup_with_endpoint(client)
    event_id = ingest_event(client, project["id"], key["api_key"]).json()["event_id"]
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]
    cancelled = client.post(
        f"/api/v1/projects/{project['id']}/deliveries/{delivery_id}/cancel",
        headers=csrf_headers(client),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    ingest_event(client, project["id"], key["api_key"], idempotency_key="retry-me")
    retry_id = [
        item["id"]
        for item in client.get("/api/v1/deliveries").json()["items"]
        if item["status"] != "cancelled"
    ][0]
    _run_worker(retry_id, monkeypatch, HttpExecutionResult(500, {}, "nope", transmitted=True))
    retried = client.post(
        f"/api/v1/projects/{project['id']}/deliveries/{retry_id}/retry",
        headers=csrf_headers(client),
    )
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    assert any(item["action"] == "delivery.manual_retry" for item in retried.json()["audit"])

    replayed = client.post(
        f"/api/v1/projects/{project['id']}/events/{event_id}/replay",
        json={"endpoint_ids": [endpoint["id"]]},
        headers=csrf_headers(client),
    )
    assert replayed.status_code == 200
    assert replayed.json()[0]["id"] != delivery_id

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
    hidden = client.get(f"/api/v1/deliveries/{delivery_id}")
    assert hidden.status_code == 404


def test_snapshot_ignores_later_endpoint_changes(client: TestClient) -> None:
    project, key, endpoint = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    delivery = client.get("/api/v1/deliveries").json()["items"][0]
    client.patch(
        f"/api/v1/endpoints/{endpoint['id']}",
        json={"url_template": "https://example.com/changed"},
        headers=csrf_headers(client),
    )
    detail = client.get(f"/api/v1/deliveries/{delivery['id']}").json()
    assert detail["request_snapshot"]["url_template"] == "https://example.com/webhooks/orders"
    assert detail["configuration_version"] == 1


def test_outbox_publisher_retry_scheduler_and_recovery(client: TestClient) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    sent: list[str] = []

    async def _publish() -> None:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            count = await publish_outbox_batch(session, sent.append)
            assert count == 1
            again = await publish_outbox_batch(session, sent.append)
            assert again == 0
        await engine.dispose()

    asyncio.run(_publish())
    assert len(sent) == 1

    async def _schedule_and_recover() -> None:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            delivery = (await session.execute(select(Delivery))).scalar_one()
            delivery.status = DeliveryStatus.RETRY_SCHEDULED
            delivery.next_retry_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            retried = await dispatch_due_retries(session, sent.append)
            assert retried == 1
            delivery = (await session.execute(select(Delivery))).scalar_one()
            delivery.status = DeliveryStatus.PROCESSING
            delivery.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            recovered = await recover_stale_deliveries(session, sent.append)
            assert recovered == 1
        await engine.dispose()

    asyncio.run(_schedule_and_recover())


def test_concurrent_workers_cannot_execute_same_delivery(client: TestClient, monkeypatch) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]
    calls = {"count": 0}

    def _slow_success(**kwargs):
        calls["count"] += 1
        return HttpExecutionResult(200, {}, "ok", transmitted=True)

    monkeypatch.setattr("app.modules.deliveries.worker.execute_http_request", _slow_success)

    async def _race_claims() -> list[bool]:
        await engine.dispose()
        worker = DeliveryWorker()

        async def _claim(owner: str) -> bool:
            async with AsyncSessionLocal() as session:
                claimed = await worker._claim(session, UUID(delivery_id), owner)
                await session.commit()
                return claimed is not None

        results = await asyncio.gather(_claim("worker-a"), _claim("worker-b"))
        await engine.dispose()
        return list(results)

    claimed = asyncio.run(_race_claims())
    assert claimed.count(True) == 1

    async def _expire_lease() -> None:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            delivery = await session.get(Delivery, UUID(delivery_id))
            assert delivery is not None
            delivery.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
        await engine.dispose()

    asyncio.run(_expire_lease())

    async def _finish() -> None:
        await engine.dispose()
        await DeliveryWorker().run(UUID(delivery_id))
        await engine.dispose()

    asyncio.run(_finish())
    detail = client.get(f"/api/v1/deliveries/{delivery_id}").json()
    assert calls["count"] == 1
    assert detail["status"] == "succeeded"
    assert detail["attempt_count"] == 1


def test_worker_crash_recovery_requeues_stale_processing(client: TestClient, monkeypatch) -> None:
    project, key, _ = _setup_with_endpoint(client)
    ingest_event(client, project["id"], key["api_key"])
    delivery_id = client.get("/api/v1/deliveries").json()["items"][0]["id"]

    async def _mark_stale() -> None:
        await engine.dispose()
        async with AsyncSessionLocal() as session:
            delivery = await session.get(Delivery, UUID(delivery_id))
            assert delivery is not None
            delivery.status = DeliveryStatus.PROCESSING
            delivery.lease_owner = "crashed-worker"
            delivery.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            recovered = await recover_stale_deliveries(session, lambda _delivery_id: None)
            assert recovered == 1
        await engine.dispose()

    asyncio.run(_mark_stale())
    _run_worker(delivery_id, monkeypatch, HttpExecutionResult(200, {}, "ok", transmitted=True))
    assert client.get(f"/api/v1/deliveries/{delivery_id}").json()["status"] == "succeeded"
