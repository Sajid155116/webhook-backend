import logging
from typing import Any

import httpx
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.redis import get_redis
from app.database.session import engine

logger = logging.getLogger(__name__)


async def check_postgres() -> dict[str, Any]:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as exc:
        logger.warning("PostgreSQL readiness check failed: %s", exc)
        return {"status": "error", "detail": "PostgreSQL is unavailable"}


async def check_redis() -> dict[str, Any]:
    try:
        pong = await get_redis().ping()
        if pong:
            return {"status": "ok"}
        return {"status": "error", "detail": "Redis ping failed"}
    except Exception as exc:
        logger.warning("Redis readiness check failed: %s", exc)
        return {"status": "error", "detail": "Redis is unavailable"}


async def check_rabbitmq(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    url = f"{settings.rabbitmq_management_url.rstrip('/')}/api/health/checks/alarms"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(
                url,
                auth=(settings.rabbitmq_user, settings.rabbitmq_password),
            )
        if response.status_code == 200:
            return {"status": "ok"}
        logger.warning("RabbitMQ readiness check returned HTTP %s", response.status_code)
        return {"status": "error", "detail": "RabbitMQ is unavailable"}
    except Exception as exc:
        logger.warning("RabbitMQ readiness check failed: %s", exc)
        return {"status": "error", "detail": "RabbitMQ is unavailable"}


async def readiness_report() -> dict[str, Any]:
    postgres = await check_postgres()
    redis = await check_redis()
    rabbitmq = await check_rabbitmq()
    checks = {
        "postgres": postgres,
        "redis": redis,
        "rabbitmq": rabbitmq,
    }
    ready = all(item["status"] == "ok" for item in checks.values())
    return {
        "status": "ready" if ready else "not_ready",
        "checks": checks,
    }
