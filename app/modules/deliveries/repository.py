from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.deliveries.models import Delivery, DeliveryAttempt, DeliveryAuditLog, DeliveryStatus


class DeliveryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, delivery_id: UUID) -> Delivery | None:
        result = await self.session.execute(
            select(Delivery)
            .options(selectinload(Delivery.endpoint), selectinload(Delivery.event), selectinload(Delivery.attempts))
            .where(Delivery.id == delivery_id)
        )
        return result.scalar_one_or_none()

    async def list_deliveries(
        self,
        *,
        organization_id: UUID,
        page: int,
        page_size: int,
        project_id: UUID | None = None,
        endpoint_id: UUID | None = None,
        event_id: UUID | None = None,
        status: DeliveryStatus | None = None,
        http_status: int | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
    ) -> tuple[list[Delivery], int]:
        filters = [Delivery.organization_id == organization_id]
        if project_id:
            filters.append(Delivery.project_id == project_id)
        if endpoint_id:
            filters.append(Delivery.endpoint_id == endpoint_id)
        if event_id:
            filters.append(Delivery.event_id == event_id)
        if status:
            filters.append(Delivery.status == status)
        if http_status:
            filters.append(Delivery.last_http_status == http_status)
        if created_from:
            filters.append(Delivery.created_at >= created_from)
        if created_to:
            filters.append(Delivery.created_at <= created_to)
        count_query = select(func.count()).select_from(Delivery).where(*filters)
        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            select(Delivery)
            .options(selectinload(Delivery.endpoint))
            .where(*filters)
            .order_by(Delivery.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    async def list_attempts(self, delivery_id: UUID) -> list[DeliveryAttempt]:
        result = await self.session.execute(
            select(DeliveryAttempt)
            .where(DeliveryAttempt.delivery_id == delivery_id)
            .order_by(DeliveryAttempt.attempt_number.asc())
        )
        return list(result.scalars().all())

    async def list_audit(self, delivery_id: UUID) -> list[DeliveryAuditLog]:
        result = await self.session.execute(
            select(DeliveryAuditLog)
            .where(DeliveryAuditLog.delivery_id == delivery_id)
            .order_by(DeliveryAuditLog.created_at.asc())
        )
        return list(result.scalars().all())
