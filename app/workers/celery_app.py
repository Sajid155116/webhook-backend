from celery import Celery

import app.database.models  # noqa: F401
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "webhook_platform",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "publish-outbox": {"task": "deliveries.publish_outbox", "schedule": 2.0},
        "dispatch-retries": {"task": "deliveries.dispatch_retries", "schedule": 2.0},
        "recover-stale-deliveries": {"task": "deliveries.recover_stale", "schedule": 10.0},
    },
)

celery_app.autodiscover_tasks(["app.workers"])
import app.workers.async_runtime  # noqa: E402,F401
import app.workers.tasks  # noqa: E402,F401
