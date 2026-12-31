import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.deliveries.dispatch import assign_delivery_idempotency, dispatch_event_deliveries
from app.modules.deliveries.models import Delivery, DeliveryStatus
from app.modules.events.models import Event
from app.modules.outbox.models import OutboxEvent, OutboxJobType, OutboxStatus
from app.modules.outbox.repository import OutboxRepository

logger = logging.getLogger(__name__)


async def publish_outbox_batch(session: AsyncSession, send_task) -> int:
    now = datetime.now(UTC)
    lease_until = now + timedelta(seconds=get_settings().delivery_lease_seconds)
    result = await session.execute(
        select(OutboxEvent)
        .where(
            or_(
                OutboxEvent.status == OutboxStatus.PENDING,
                (OutboxEvent.status == OutboxStatus.CLAIMED) & (OutboxEvent.lease_expires_at < now),
            )
        )
        .order_by(OutboxEvent.created_at.asc())
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    records = list(result.scalars().all())
    published = 0
    for record in records:
        record.status = OutboxStatus.CLAIMED
        record.claimed_at = now
        record.lease_expires_at = lease_until
        record.attempts += 1
    await session.commit()

    for record in records:
        try:
            if record.job_type == OutboxJobType.EVENT.value and record.delivery_id is None:
                await _materialize_legacy_event(session, record)
            if record.delivery_id is not None:
                send_task(str(record.delivery_id))
                delivery = await session.get(Delivery, record.delivery_id)
                if delivery and delivery.status == DeliveryStatus.PENDING:
                    delivery.status = DeliveryStatus.QUEUED
            record.status = OutboxStatus.PUBLISHED
            record.published_at = datetime.now(UTC)
            record.last_error = None
            published += 1
        except Exception as exc:
            record.status = OutboxStatus.PENDING
            record.last_error = str(exc)[:500]
            logger.exception("Failed to publish outbox record %s", record.id)
        await session.commit()
    return published


async def dispatch_due_retries(session: AsyncSession, send_task) -> int:
    now = datetime.now(UTC)
    result = await session.execute(
        select(Delivery)
        .where(
            Delivery.status == DeliveryStatus.RETRY_SCHEDULED,
            Delivery.next_retry_at.is_not(None),
            Delivery.next_retry_at <= now,
        )
        .order_by(Delivery.next_retry_at.asc())
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    deliveries = list(result.scalars().all())
    outbox = OutboxRepository(session)
    for delivery in deliveries:
        delivery.status = DeliveryStatus.QUEUED
        delivery.next_retry_at = None
        outbox.add(
            OutboxEvent(
                event_id=delivery.event_id,
                delivery_id=delivery.id,
                organization_id=delivery.organization_id,
                project_id=delivery.project_id,
                event_type="retry",
                job_type=OutboxJobType.DELIVERY.value,
                status=OutboxStatus.PENDING,
            )
        )
    await session.commit()
    return len(deliveries)


async def recover_stale_deliveries(session: AsyncSession, send_task) -> int:
    now = datetime.now(UTC)
    result = await session.execute(
        select(Delivery)
        .where(
            Delivery.status == DeliveryStatus.PROCESSING,
            Delivery.lease_expires_at.is_not(None),
            Delivery.lease_expires_at < now,
        )
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    deliveries = list(result.scalars().all())
    stale_before = now - timedelta(seconds=get_settings().delivery_lease_seconds)
    queued_result = await session.execute(
        select(Delivery)
        .where(
            Delivery.status.in_([DeliveryStatus.PENDING, DeliveryStatus.QUEUED]),
            Delivery.updated_at < stale_before,
        )
        .limit(50)
        .with_for_update(skip_locked=True)
    )
    queued = list(queued_result.scalars().all())
    outbox = OutboxRepository(session)
    recovered = 0
    for delivery in deliveries + queued:
        delivery.status = DeliveryStatus.QUEUED
        delivery.lease_owner = None
        delivery.lease_expires_at = None
        outbox.add(
            OutboxEvent(
                event_id=delivery.event_id,
                delivery_id=delivery.id,
                organization_id=delivery.organization_id,
                project_id=delivery.project_id,
                event_type="recovery",
                job_type=OutboxJobType.DELIVERY.value,
                status=OutboxStatus.PENDING,
            )
        )
        recovered += 1
    await session.commit()
    return recovered


async def _materialize_legacy_event(session: AsyncSession, record: OutboxEvent) -> None:
    event = await session.get(Event, record.event_id)
    if event is None:
        return
    existing = await session.execute(select(Delivery.id).where(Delivery.event_id == event.id).limit(1))
    if existing.scalar_one_or_none() is not None:
        return
    deliveries = await dispatch_event_deliveries(session, event)
    for delivery in deliveries:
        assign_delivery_idempotency(delivery)
        session.add(
            OutboxEvent(
                event_id=event.id,
                delivery_id=delivery.id,
                organization_id=event.organization_id,
                project_id=event.project_id,
                event_type=event.event_type,
                job_type=OutboxJobType.DELIVERY.value,
                status=OutboxStatus.PENDING,
            )
        )
