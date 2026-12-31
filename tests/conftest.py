import asyncio
from collections.abc import Generator

import pytest
from app.database.session import engine
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy import text


async def _truncate_tables() -> None:
    await engine.dispose()
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE delivery_audit_logs, delivery_attempts, outbox_events, deliveries, "
                "endpoint_config_versions, events, api_keys, webhook_endpoints, projects, "
                "refresh_sessions, users, organizations "
                "RESTART IDENTITY CASCADE"
            )
        )
    await engine.dispose()


@pytest.fixture(autouse=True)
def clean_database() -> Generator[None, None, None]:
    asyncio.run(_truncate_tables())
    yield
    asyncio.run(_truncate_tables())


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


def csrf_headers(client: TestClient) -> dict[str, str]:
    response = client.get("/api/v1/auth/csrf")
    token = response.json()["csrf_token"]
    return {"X-CSRF-Token": token}
