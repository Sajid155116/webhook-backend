from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.events.models import Event, EventStatus


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, event_id: UUID) -> Event | None:
        result = await self.session.execute(
            select(Event).options(selectinload(Event.project)).where(Event.id == event_id)
        )
        return result.scalar_one_or_none()

    async def get_by_idempotency(self, project_id: UUID, idempotency_key: str) -> Event | None:
        result = await self.session.execute(
            select(Event).where(Event.project_id == project_id, Event.idempotency_key == idempotency_key)
        )
        return result.scalar_one_or_none()

    async def list_events(
        self,
        *,
        page: int,
        page_size: int,
        organization_id: UUID | None = None,
        project_id: UUID | None = None,
        event_type: str | None = None,
        status: EventStatus | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        search: str | None = None,
        sort: str = "desc",
    ) -> tuple[list[Event], int]:
        query: Select[tuple[Event]] = select(Event).options(selectinload(Event.project))
        count_query = select(func.count()).select_from(Event)
        query, count_query = self._apply_filters(
            query,
            count_query,
            organization_id=organization_id,
            project_id=project_id,
            event_type=event_type,
            status=status,
            created_from=created_from,
            created_to=created_to,
            search=search,
        )
        total = int((await self.session.execute(count_query)).scalar_one())
        order = Event.created_at.asc() if sort == "asc" else Event.created_at.desc()
        result = await self.session.execute(
            query.order_by(order).offset((page - 1) * page_size).limit(page_size)
        )
        return list(result.scalars().all()), total

    async def count_for_organization(self, organization_id: UUID) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(Event).where(Event.organization_id == organization_id)
        )
        return int(result.scalar_one())

    async def count_all(self) -> int:
        result = await self.session.execute(select(func.count()).select_from(Event))
        return int(result.scalar_one())

    async def counts_by_status(self) -> dict[str, int]:
        result = await self.session.execute(select(Event.status, func.count()).group_by(Event.status))
        return {status.value: int(count) for status, count in result.all()}

    def add(self, event: Event) -> None:
        self.session.add(event)

    def _apply_filters(
        self,
        query: Select[tuple[Event]],
        count_query: Select[tuple[int]],
        *,
        organization_id: UUID | None,
        project_id: UUID | None,
        event_type: str | None,
        status: EventStatus | None,
        created_from: datetime | None,
        created_to: datetime | None,
        search: str | None,
    ) -> tuple[Select[tuple[Event]], Select[tuple[int]]]:
        if organization_id:
            query = query.where(Event.organization_id == organization_id)
            count_query = count_query.where(Event.organization_id == organization_id)
        if project_id:
            query = query.where(Event.project_id == project_id)
            count_query = count_query.where(Event.project_id == project_id)
        if event_type:
            query = query.where(Event.event_type == event_type)
            count_query = count_query.where(Event.event_type == event_type)
        if status:
            query = query.where(Event.status == status)
            count_query = count_query.where(Event.status == status)
        if created_from:
            query = query.where(Event.created_at >= created_from)
            count_query = count_query.where(Event.created_at >= created_from)
        if created_to:
            query = query.where(Event.created_at <= created_to)
            count_query = count_query.where(Event.created_at <= created_to)
        if search:
            try:
                event_id = UUID(search)
            except ValueError:
                event_id = None
            if event_id:
                query = query.where(Event.id == event_id)
                count_query = count_query.where(Event.id == event_id)
            else:
                query = query.where(Event.event_type.ilike(f"%{search.lower()}%"))
                count_query = count_query.where(Event.event_type.ilike(f"%{search.lower()}%"))
        return query, count_query
