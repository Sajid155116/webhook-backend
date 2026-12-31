import logging
from uuid import UUID

from app.database.session import AsyncSessionLocal
from app.modules.deliveries.publisher import dispatch_due_retries, publish_outbox_batch, recover_stale_deliveries
from app.modules.deliveries.worker import DeliveryWorker
from app.workers.async_runtime import run_async
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="platform.ping")
def ping() -> str:
    logger.info("Celery worker ping received")
    return "pong"


@celery_app.task(name="deliveries.execute", bind=True, max_retries=0)
def execute_delivery(self, delivery_id: str) -> str:
    run_async(DeliveryWorker().run(UUID(delivery_id)))
    return delivery_id


@celery_app.task(name="deliveries.publish_outbox")
def publish_outbox() -> int:
    return run_async(_publish_outbox())


@celery_app.task(name="deliveries.dispatch_retries")
def dispatch_retries() -> int:
    return run_async(_dispatch_retries())


@celery_app.task(name="deliveries.recover_stale")
def recover_stale() -> int:
    return run_async(_recover_stale())


def _send_delivery(delivery_id: str) -> None:
    execute_delivery.delay(delivery_id)


async def _publish_outbox() -> int:
    async with AsyncSessionLocal() as session:
        return await publish_outbox_batch(session, _send_delivery)


async def _dispatch_retries() -> int:
    async with AsyncSessionLocal() as session:
        return await dispatch_due_retries(session, _send_delivery)


async def _recover_stale() -> int:
    async with AsyncSessionLocal() as session:
        return await recover_stale_deliveries(session, _send_delivery)
