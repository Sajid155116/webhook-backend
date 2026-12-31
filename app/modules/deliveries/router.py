from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.deliveries.models import DeliveryStatus
from app.modules.deliveries.schemas import (
    DeliveryAttemptRead,
    DeliveryDetail,
    DeliveryListItem,
    DeliveryMetrics,
    PaginatedDeliveries,
    ReplayRequest,
)
from app.modules.deliveries.service import DeliveryService

router = APIRouter(tags=["deliveries"])


@router.get("/deliveries", response_model=PaginatedDeliveries)
async def list_organization_deliveries(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: UUID | None = Query(default=None),
    endpoint_id: UUID | None = Query(default=None),
    event_id: UUID | None = Query(default=None),
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    http_status: int | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedDeliveries:
    return await DeliveryService(session).list_for_owner(
        user,
        page=page,
        page_size=page_size,
        project_id=project_id,
        endpoint_id=endpoint_id,
        event_id=event_id,
        status_filter=status_filter,
        http_status=http_status,
        created_from=created_from,
        created_to=created_to,
    )


@router.get("/deliveries/metrics", response_model=DeliveryMetrics)
async def delivery_metrics(
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> DeliveryMetrics:
    return await DeliveryService(session).metrics(user)


@router.get("/deliveries/{delivery_id}", response_model=DeliveryDetail)
async def get_organization_delivery(
    delivery_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> DeliveryDetail:
    return await DeliveryService(session).get_for_owner(user, delivery_id)


@router.get("/projects/{project_id}/deliveries", response_model=PaginatedDeliveries)
async def list_project_deliveries(
    project_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    endpoint_id: UUID | None = Query(default=None),
    event_id: UUID | None = Query(default=None),
    status_filter: DeliveryStatus | None = Query(default=None, alias="status"),
    http_status: int | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedDeliveries:
    return await DeliveryService(session).list_for_owner(
        user,
        page=page,
        page_size=page_size,
        project_id=project_id,
        endpoint_id=endpoint_id,
        event_id=event_id,
        status_filter=status_filter,
        http_status=http_status,
        created_from=created_from,
        created_to=created_to,
    )


@router.get("/projects/{project_id}/deliveries/{delivery_id}", response_model=DeliveryDetail)
async def get_project_delivery(
    project_id: UUID,
    delivery_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> DeliveryDetail:
    return await DeliveryService(session).get_for_owner(user, delivery_id, project_id)


@router.get("/projects/{project_id}/deliveries/{delivery_id}/attempts", response_model=list[DeliveryAttemptRead])
async def list_project_delivery_attempts(
    project_id: UUID,
    delivery_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> list[DeliveryAttemptRead]:
    return await DeliveryService(session).list_attempts(user, delivery_id, project_id)


@router.post("/projects/{project_id}/deliveries/{delivery_id}/retry", response_model=DeliveryDetail)
async def retry_project_delivery(
    project_id: UUID,
    delivery_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> DeliveryDetail:
    return await DeliveryService(session).retry(user, delivery_id, project_id)


@router.post("/projects/{project_id}/deliveries/{delivery_id}/cancel", response_model=DeliveryDetail)
async def cancel_project_delivery(
    project_id: UUID,
    delivery_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> DeliveryDetail:
    return await DeliveryService(session).cancel(user, delivery_id, project_id)


@router.post("/projects/{project_id}/events/{event_id}/replay", response_model=list[DeliveryListItem])
async def replay_project_event(
    project_id: UUID,
    event_id: UUID,
    payload: ReplayRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> list[DeliveryListItem]:
    return await DeliveryService(session).replay(user, project_id, event_id, payload.endpoint_ids)
