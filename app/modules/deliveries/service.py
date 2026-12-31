from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import get_owned_project
from app.modules.authentication.models import User
from app.modules.deliveries.dispatch import assign_delivery_idempotency, refresh_event_status
from app.modules.deliveries.models import Delivery, DeliveryAttempt, DeliveryAuditLog, DeliveryStatus
from app.modules.deliveries.repository import DeliveryRepository
from app.modules.deliveries.retry import normalize_retry_policy
from app.modules.deliveries.schemas import (
    DeliveryAttemptRead,
    DeliveryAuditRead,
    DeliveryDetail,
    DeliveryListItem,
    DeliveryMetrics,
    PaginatedDeliveries,
)
from app.modules.endpoints.config import snapshot_config
from app.modules.endpoints.models import WebhookEndpoint
from app.modules.events.models import Event
from app.modules.outbox.models import OutboxEvent, OutboxJobType, OutboxStatus


class DeliveryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.deliveries = DeliveryRepository(session)

    async def list_for_owner(
        self,
        user: User,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None,
        endpoint_id: UUID | None,
        event_id: UUID | None,
        status_filter: DeliveryStatus | None,
        http_status: int | None,
        created_from: datetime | None,
        created_to: datetime | None,
    ) -> PaginatedDeliveries:
        if project_id is not None:
            await get_owned_project(self.session, user, project_id)
        items, total = await self.deliveries.list_deliveries(
            organization_id=user.organization_id,  # type: ignore[arg-type]
            page=page,
            page_size=page_size,
            project_id=project_id,
            endpoint_id=endpoint_id,
            event_id=event_id,
            status=status_filter,
            http_status=http_status,
            created_from=created_from,
            created_to=created_to,
        )
        return PaginatedDeliveries(
            items=[self._list_item(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_for_owner(self, user: User, delivery_id: UUID, project_id: UUID | None = None) -> DeliveryDetail:
        delivery = await self._owned(user, delivery_id, project_id)
        attempts = await self.deliveries.list_attempts(delivery.id)
        audit = await self.deliveries.list_audit(delivery.id)
        snapshot = dict(delivery.request_snapshot)
        snapshot.pop("signing_secret_encrypted", None)
        snapshot.pop("auth_config_encrypted", None)
        warning = None
        if delivery.status == DeliveryStatus.UNKNOWN:
            warning = (
                "The destination may already have processed this request. "
                "Retry only if the receiver is idempotent."
            )
        return DeliveryDetail(
            **self._list_item(delivery).model_dump(),
            event_payload=delivery.event.payload if delivery.event else {},
            event_type=delivery.event.event_type if delivery.event else "",
            request_snapshot=snapshot,
            attempts=[DeliveryAttemptRead.model_validate(item, from_attributes=True) for item in attempts],
            audit=[
                DeliveryAuditRead(
                    id=item.id,
                    actor=item.actor,
                    action=item.action,
                    previous_state=item.previous_state,
                    new_state=item.new_state,
                    reason=item.reason,
                    metadata=item.metadata_json,
                    created_at=item.created_at,
                )
                for item in audit
            ],
            idempotency_key=delivery.idempotency_key,
            replay_of_delivery_id=delivery.replay_of_delivery_id,
            warning=warning,
        )

    async def list_attempts(
        self,
        user: User,
        delivery_id: UUID,
        project_id: UUID | None = None,
    ) -> list[DeliveryAttemptRead]:
        delivery = await self._owned(user, delivery_id, project_id)
        attempts = await self.deliveries.list_attempts(delivery.id)
        return [DeliveryAttemptRead.model_validate(item, from_attributes=True) for item in attempts]

    async def retry(self, user: User, delivery_id: UUID, project_id: UUID | None = None) -> DeliveryDetail:
        delivery = await self._owned(user, delivery_id, project_id)
        if delivery.status not in {DeliveryStatus.FAILED, DeliveryStatus.UNKNOWN, DeliveryStatus.RETRY_SCHEDULED}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Delivery cannot be retried in its current state",
            )
        previous = delivery.status.value
        delivery.status = DeliveryStatus.QUEUED
        delivery.next_retry_at = None
        delivery.completed_at = None
        if delivery.attempt_count >= delivery.max_attempts:
            delivery.max_attempts = delivery.attempt_count + 1
        self._enqueue(delivery)
        self._audit(
            delivery,
            actor=str(user.id),
            action="delivery.manual_retry",
            previous=previous,
            new=delivery.status.value,
        )
        await refresh_event_status(self.session, delivery.event_id)
        await self.session.commit()
        return await self.get_for_owner(user, delivery.id, project_id)

    async def cancel(self, user: User, delivery_id: UUID, project_id: UUID | None = None) -> DeliveryDetail:
        delivery = await self._owned(user, delivery_id, project_id)
        if delivery.status not in {DeliveryStatus.PENDING, DeliveryStatus.QUEUED, DeliveryStatus.RETRY_SCHEDULED}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only pending deliveries can be cancelled")
        previous = delivery.status.value
        delivery.status = DeliveryStatus.CANCELLED
        delivery.next_retry_at = None
        self._audit(
            delivery,
            actor=str(user.id),
            action="delivery.cancelled",
            previous=previous,
            new=delivery.status.value,
        )
        await refresh_event_status(self.session, delivery.event_id)
        await self.session.commit()
        return await self.get_for_owner(user, delivery.id, project_id)

    async def replay(
        self,
        user: User,
        project_id: UUID,
        event_id: UUID,
        endpoint_ids: list[UUID],
    ) -> list[DeliveryListItem]:
        await get_owned_project(self.session, user, project_id)
        event = await self.session.get(Event, event_id)
        if event is None or event.organization_id != user.organization_id or event.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
        created: list[Delivery] = []
        for endpoint_id in endpoint_ids:
            endpoint = await self.session.get(WebhookEndpoint, endpoint_id)
            if (
                endpoint is None
                or endpoint.organization_id != user.organization_id
                or endpoint.project_id != project_id
                or endpoint.deleted_at is not None
            ):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Endpoint not found")
            generation = await self._next_generation(event.id, endpoint.id)
            original = await self.session.execute(
                select(Delivery)
                .where(Delivery.event_id == event.id, Delivery.endpoint_id == endpoint.id)
                .order_by(Delivery.generation.asc())
                .limit(1)
            )
            original_delivery = original.scalar_one_or_none()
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
                replay_of_delivery_id=original_delivery.id if original_delivery else None,
                max_attempts=policy["max_attempts"],
                retry_policy=policy,
                configuration_version=endpoint.config_version,
                request_snapshot=snapshot,
                idempotency_key="",
            )
            self.session.add(delivery)
            await self.session.flush()
            assign_delivery_idempotency(delivery)
            self._enqueue(delivery)
            self._audit(
                delivery,
                actor=str(user.id),
                action="event.replay_requested",
                previous=None,
                new=delivery.status.value,
                event_id=event.id,
            )
            created.append(delivery)
        await refresh_event_status(self.session, event.id)
        await self.session.commit()
        return [self._list_item(item) for item in created]

    async def metrics(self, user: User) -> DeliveryMetrics:
        org_id = user.organization_id
        total = await self._count(Delivery.organization_id == org_id)
        succeeded = await self._count(Delivery.organization_id == org_id, Delivery.status == DeliveryStatus.SUCCEEDED)
        failed = await self._count(Delivery.organization_id == org_id, Delivery.status == DeliveryStatus.FAILED)
        unknown = await self._count(Delivery.organization_id == org_id, Delivery.status == DeliveryStatus.UNKNOWN)
        processing = await self._count(Delivery.organization_id == org_id, Delivery.status == DeliveryStatus.PROCESSING)
        backlog = await self._count(
            Delivery.organization_id == org_id,
            Delivery.status.in_([DeliveryStatus.PENDING, DeliveryStatus.QUEUED, DeliveryStatus.RETRY_SCHEDULED]),
        )
        retry_count = int(
            (
                await self.session.execute(
                    select(func.coalesce(func.sum(Delivery.attempt_count), 0)).where(
                        Delivery.organization_id == org_id,
                        Delivery.attempt_count > 1,
                    )
                )
            ).scalar_one()
        )
        avg = (
            await self.session.execute(
                select(func.avg(DeliveryAttempt.duration_ms)).where(
                    DeliveryAttempt.delivery_id.in_(select(Delivery.id).where(Delivery.organization_id == org_id))
                )
            )
        ).scalar_one()
        oldest = (
            await self.session.execute(
                select(func.min(Delivery.created_at)).where(
                    Delivery.organization_id == org_id,
                    Delivery.status.in_([DeliveryStatus.PENDING, DeliveryStatus.QUEUED]),
                )
            )
        ).scalar_one()
        return DeliveryMetrics(
            total_deliveries=total,
            successful_deliveries=succeeded,
            failed_deliveries=failed,
            retry_count=retry_count,
            unknown_outcomes=unknown,
            average_duration_ms=float(avg) if avg is not None else None,
            queue_backlog=backlog,
            oldest_pending_created_at=oldest,
            processing_count=processing,
        )

    async def _owned(self, user: User, delivery_id: UUID, project_id: UUID | None) -> Delivery:
        delivery = await self.deliveries.get_by_id(delivery_id)
        if delivery is None or delivery.organization_id != user.organization_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")
        if project_id is not None and delivery.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Delivery not found")
        return delivery

    def _list_item(self, delivery: Delivery) -> DeliveryListItem:
        endpoint_name = delivery.endpoint.name if delivery.endpoint else None
        destination = ""
        if delivery.request_snapshot:
            destination = str(delivery.request_snapshot.get("url_template") or "")
        return DeliveryListItem(
            id=delivery.id,
            event_id=delivery.event_id,
            endpoint_id=delivery.endpoint_id,
            endpoint_name=endpoint_name,
            organization_id=delivery.organization_id,
            project_id=delivery.project_id,
            destination_url=destination,
            status=delivery.status,
            attempt_count=delivery.attempt_count,
            max_attempts=delivery.max_attempts,
            last_http_status=delivery.last_http_status,
            last_error_code=delivery.last_error_code,
            last_error_message=delivery.last_error_message,
            next_retry_at=delivery.next_retry_at,
            last_attempt_at=delivery.last_attempt_at,
            created_at=delivery.created_at,
            configuration_version=delivery.configuration_version,
        )

    def _enqueue(self, delivery: Delivery) -> None:
        self.session.add(
            OutboxEvent(
                event_id=delivery.event_id,
                delivery_id=delivery.id,
                organization_id=delivery.organization_id,
                project_id=delivery.project_id,
                event_type="manual",
                job_type=OutboxJobType.DELIVERY.value,
                status=OutboxStatus.PENDING,
            )
        )

    def _audit(
        self,
        delivery: Delivery,
        *,
        actor: str,
        action: str,
        previous: str | None,
        new: str | None,
        event_id: UUID | None = None,
    ) -> None:
        self.session.add(
            DeliveryAuditLog(
                delivery_id=delivery.id,
                event_id=event_id or delivery.event_id,
                organization_id=delivery.organization_id,
                project_id=delivery.project_id,
                actor=actor,
                action=action,
                previous_state=previous,
                new_state=new,
                reason=None,
                metadata_json={},
            )
        )

    async def _next_generation(self, event_id: UUID, endpoint_id: UUID) -> int:
        current = (
            await self.session.execute(
                select(func.max(Delivery.generation)).where(
                    Delivery.event_id == event_id,
                    Delivery.endpoint_id == endpoint_id,
                )
            )
        ).scalar_one()
        return 0 if current is None else int(current) + 1

    async def _count(self, *filters) -> int:
        query = select(func.count()).select_from(Delivery).where(*filters)
        return int((await self.session.execute(query)).scalar_one())
