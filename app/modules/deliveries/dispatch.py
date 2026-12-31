from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.deliveries.models import Delivery, DeliveryAuditLog, DeliveryStatus
from app.modules.deliveries.retry import normalize_retry_policy
from app.modules.endpoints.config import snapshot_config
from app.modules.endpoints.models import EndpointStatus, WebhookEndpoint
from app.modules.events.models import Event, EventStatus
from app.modules.outbox.models import OutboxEvent, OutboxJobType, OutboxStatus


async def dispatch_event_deliveries(session: AsyncSession, event: Event) -> list[Delivery]:
    endpoints = await _matching_endpoints(session, event)
    deliveries: list[Delivery] = []
    for endpoint in endpoints:
        delivery = _build_delivery(event, endpoint, generation=0)
        session.add(delivery)
        await session.flush()
        session.add(
            OutboxEvent(
                event_id=event.id,
                delivery_id=delivery.id,
                organization_id=event.organization_id,
                project_id=event.project_id,
                event_type=event.event_type,
                job_type=OutboxJobType.DELIVERY.value,
                status=OutboxStatus.PENDING,
                attempts=0,
            )
        )
        session.add(
            DeliveryAuditLog(
                delivery_id=delivery.id,
                event_id=event.id,
                organization_id=event.organization_id,
                project_id=event.project_id,
                actor="system",
                action="delivery.created",
                previous_state=None,
                new_state=DeliveryStatus.PENDING.value,
                reason="Event matched an active subscribed endpoint",
                metadata_json={"endpoint_id": str(endpoint.id), "configuration_version": endpoint.config_version},
            )
        )
        deliveries.append(delivery)
        assign_delivery_idempotency(delivery)
    if deliveries:
        event.status = EventStatus.PROCESSING
    else:
        event.status = EventStatus.DELIVERED
    return deliveries


async def refresh_event_status(session: AsyncSession, event_id: UUID) -> None:
    event = await session.get(Event, event_id)
    if event is None:
        return
    result = await session.execute(select(Delivery.status).where(Delivery.event_id == event_id))
    statuses = [row[0] for row in result.all()]
    if not statuses:
        event.status = EventStatus.DELIVERED
        return
    terminal_success = {DeliveryStatus.SUCCEEDED, DeliveryStatus.CANCELLED}
    if all(status == DeliveryStatus.SUCCEEDED for status in statuses):
        event.status = EventStatus.DELIVERED
    elif any(
        status
        in {
            DeliveryStatus.PENDING,
            DeliveryStatus.QUEUED,
            DeliveryStatus.PROCESSING,
            DeliveryStatus.RETRY_SCHEDULED,
        }
        for status in statuses
    ):
        event.status = EventStatus.PROCESSING
    elif any(status == DeliveryStatus.SUCCEEDED for status in statuses) and any(
        status in {DeliveryStatus.FAILED, DeliveryStatus.UNKNOWN, DeliveryStatus.CANCELLED} for status in statuses
    ):
        event.status = EventStatus.PARTIALLY_FAILED
    elif all(
        status in {DeliveryStatus.FAILED, DeliveryStatus.UNKNOWN, DeliveryStatus.CANCELLED} for status in statuses
    ):
        event.status = EventStatus.FAILED
    elif all(status in terminal_success for status in statuses):
        event.status = EventStatus.DELIVERED


async def _matching_endpoints(session: AsyncSession, event: Event) -> list[WebhookEndpoint]:
    result = await session.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.project_id == event.project_id,
            WebhookEndpoint.organization_id == event.organization_id,
            WebhookEndpoint.status == EndpointStatus.ACTIVE,
            WebhookEndpoint.deleted_at.is_(None),
        )
    )
    matched = []
    for endpoint in result.scalars().all():
        subscribed = endpoint.subscribed_events or []
        if not subscribed or event.event_type in subscribed:
            matched.append(endpoint)
    return matched


def _build_delivery(
    event: Event,
    endpoint: WebhookEndpoint,
    *,
    generation: int,
    replay_of_delivery_id: UUID | None = None,
) -> Delivery:
    policy = normalize_retry_policy(endpoint.retry_policy)
    snapshot = snapshot_config(endpoint)
    snapshot["signing_secret_encrypted"] = endpoint.signing_secret_encrypted
    snapshot["retry_policy"] = policy
    delivery = Delivery(
        event_id=event.id,
        endpoint_id=endpoint.id,
        organization_id=event.organization_id,
        project_id=event.project_id,
        status=DeliveryStatus.PENDING,
        generation=generation,
        replay_of_delivery_id=replay_of_delivery_id,
        attempt_count=0,
        max_attempts=policy["max_attempts"],
        retry_policy=policy,
        configuration_version=endpoint.config_version,
        request_snapshot=snapshot,
        idempotency_key="",
    )
    return delivery


def assign_delivery_idempotency(delivery: Delivery) -> None:
    delivery.idempotency_key = str(delivery.id)
