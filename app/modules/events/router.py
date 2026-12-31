from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.events.models import EventStatus
from app.modules.events.schemas import EventAccepted, EventDetail, EventIngestRequest, PaginatedEvents
from app.modules.events.service import EventService

router = APIRouter(tags=["events"])


def _bearer_token(request: Request) -> str:
    authorization = request.headers.get("authorization")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key is required")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key is required")
    return token


@router.post("/projects/{project_id}/events", response_model=EventAccepted, status_code=202)
async def ingest_event(
    project_id: UUID,
    payload: EventIngestRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> EventAccepted:
    return await EventService(session).ingest(
        project_id=project_id,
        raw_api_key=_bearer_token(request),
        payload=payload,
        idempotency_key=idempotency_key,
    )


@router.get("/events", response_model=PaginatedEvents)
async def list_organization_events(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None, max_length=128),
    status_filter: EventStatus | None = Query(default=None, alias="status"),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    search: str | None = Query(default=None, max_length=255),
    sort: str = Query(default="desc", pattern="^(asc|desc)$"),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedEvents:
    return await EventService(session).list_for_owner(
        user,
        page=page,
        page_size=page_size,
        project_id=project_id,
        event_type=event_type,
        status_filter=status_filter,
        created_from=created_from,
        created_to=created_to,
        search=search,
        sort=sort,
    )


@router.get("/events/{event_id}", response_model=EventDetail)
async def get_organization_event(
    event_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EventDetail:
    return await EventService(session).get_for_owner(user, event_id)


@router.get("/projects/{project_id}/events", response_model=PaginatedEvents)
async def list_project_events(
    project_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    event_type: str | None = Query(default=None, max_length=128),
    status_filter: EventStatus | None = Query(default=None, alias="status"),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    search: str | None = Query(default=None, max_length=255),
    sort: str = Query(default="desc", pattern="^(asc|desc)$"),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedEvents:
    return await EventService(session).list_for_owner(
        user,
        page=page,
        page_size=page_size,
        project_id=project_id,
        event_type=event_type,
        status_filter=status_filter,
        created_from=created_from,
        created_to=created_to,
        search=search,
        sort=sort,
    )


@router.get("/projects/{project_id}/events/{event_id}", response_model=EventDetail)
async def get_project_event(
    project_id: UUID,
    event_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EventDetail:
    return await EventService(session).get_for_owner(user, event_id, project_id=project_id)
