import hashlib
import json
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.tenancy import get_owned_project
from app.modules.api_keys.service import ApiKeyService
from app.modules.authentication.models import User
from app.modules.deliveries.dispatch import dispatch_event_deliveries
from app.modules.events.models import Event, EventStatus
from app.modules.events.repository import EventRepository
from app.modules.events.schemas import (
    EventAccepted,
    EventDetail,
    EventIngestRequest,
    EventListItem,
    EventProjectSummary,
    PaginatedEvents,
)
from app.modules.organizations.repository import OrganizationRepository


def request_hash(event_type: str, payload: dict) -> str:
    canonical = json.dumps({"event_type": event_type, "payload": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class EventService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.events = EventRepository(session)
        self.organizations = OrganizationRepository(session)

    async def ingest(
        self,
        *,
        project_id: UUID,
        raw_api_key: str,
        payload: EventIngestRequest,
        idempotency_key: str | None,
    ) -> EventAccepted:
        settings = get_settings()
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key header is required")
        idempotency_key = idempotency_key.strip()
        if len(idempotency_key) > settings.idempotency_key_max_length:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Idempotency-Key is too long")

        encoded_payload = json.dumps(payload.payload, separators=(",", ":")).encode("utf-8")
        if len(encoded_payload) > settings.event_payload_max_bytes:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Event payload is too large")

        api_key = await ApiKeyService(self.session).authenticate(raw_api_key, project_id)
        digest = request_hash(payload.event_type, payload.payload)

        existing = await self.events.get_by_idempotency(project_id, idempotency_key)
        if existing is not None:
            await self.session.commit()
            return self._replay_or_conflict(existing, digest)

        event = Event(
            organization_id=api_key.organization_id,
            project_id=project_id,
            api_key_id=api_key.id,
            event_type=payload.event_type,
            payload=payload.payload,
            status=EventStatus.PENDING,
            idempotency_key=idempotency_key,
            request_hash=digest,
        )
        self.events.add(event)
        await self.session.flush()
        await dispatch_event_deliveries(self.session, event)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            existing = await self.events.get_by_idempotency(project_id, idempotency_key)
            if existing is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Unable to persist event idempotently",
                ) from None
            return self._replay_or_conflict(existing, digest)

        await self.session.refresh(event)
        return EventAccepted(
            event_id=event.id,
            event_type=event.event_type,
            status=event.status,
            created_at=event.created_at,
        )

    async def list_for_owner(
        self,
        user: User,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None,
        event_type: str | None,
        status_filter: EventStatus | None,
        created_from: datetime | None,
        created_to: datetime | None,
        search: str | None,
        sort: str,
    ) -> PaginatedEvents:
        if project_id is not None:
            await get_owned_project(self.session, user, project_id)
        items, total = await self.events.list_events(
            page=page,
            page_size=page_size,
            organization_id=user.organization_id,
            project_id=project_id,
            event_type=event_type,
            status=status_filter,
            created_from=created_from,
            created_to=created_to,
            search=search,
            sort=sort,
        )
        return PaginatedEvents(
            items=[self._list_item(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_for_owner(self, user: User, event_id: UUID, project_id: UUID | None = None) -> EventDetail:
        event = await self.events.get_by_id(event_id)
        if event is None or event.organization_id != user.organization_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
        if project_id is not None and event.project_id != project_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
        return self._detail(event)

    async def list_for_admin(
        self,
        *,
        page: int,
        page_size: int,
        organization_id: UUID | None,
        project_id: UUID | None,
        event_type: str | None,
        status_filter: EventStatus | None,
        search: str | None,
    ) -> PaginatedEvents:
        items, total = await self.events.list_events(
            page=page,
            page_size=page_size,
            organization_id=organization_id,
            project_id=project_id,
            event_type=event_type,
            status=status_filter,
            search=search,
        )
        organization_names: dict[UUID, str] = {}
        result_items = []
        for item in items:
            if item.organization_id not in organization_names:
                organization = await self.organizations.get_by_id(item.organization_id)
                organization_names[item.organization_id] = organization.name if organization else ""
            result_items.append(
                self._list_item(item, organization_name=organization_names[item.organization_id] or None)
            )
        return PaginatedEvents(items=result_items, total=total, page=page, page_size=page_size)

    def _replay_or_conflict(self, existing: Event, digest: str) -> EventAccepted:
        if existing.request_hash != digest:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency-Key was reused with a different payload",
            )
        return EventAccepted(
            event_id=existing.id,
            event_type=existing.event_type,
            status=existing.status,
            created_at=existing.created_at,
        )

    def _list_item(self, event: Event, organization_name: str | None = None) -> EventListItem:
        return EventListItem(
            id=event.id,
            organization_id=event.organization_id,
            project_id=event.project_id,
            event_type=event.event_type,
            status=event.status,
            created_at=event.created_at,
            project_name=event.project.name if event.project else None,
            organization_name=organization_name,
        )

    def _detail(self, event: Event) -> EventDetail:
        project = None
        if event.project is not None:
            project = EventProjectSummary(id=event.project.id, name=event.project.name, slug=event.project.slug)
        return EventDetail(
            **self._list_item(event).model_dump(),
            payload=event.payload,
            updated_at=event.updated_at,
            project=project,
        )
