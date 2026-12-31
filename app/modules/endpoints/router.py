from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.endpoints.models import EndpointStatus
from app.modules.endpoints.schemas import (
    CurlParseRequest,
    CurlParseResponse,
    EndpointCreated,
    EndpointCreateRequest,
    EndpointPreviewRequest,
    EndpointRead,
    EndpointSecretRotated,
    EndpointUpdateRequest,
    EndpointValidateRequest,
    PaginatedEndpoints,
    RenderedRequest,
)
from app.modules.endpoints.service import EndpointService

router = APIRouter(prefix="/endpoints", tags=["endpoints"])
project_router = APIRouter(prefix="/projects/{project_id}/endpoints", tags=["endpoints"])


@router.post("", response_model=EndpointCreated, status_code=201)
async def create_endpoint(
    payload: EndpointCreateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointCreated:
    return await EndpointService(session).create(user, payload)


@router.get("", response_model=PaginatedEndpoints)
async def list_endpoints(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: UUID | None = Query(default=None),
    status_filter: EndpointStatus | None = Query(default=None, alias="status"),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedEndpoints:
    return await EndpointService(session).list(
        user,
        page=page,
        page_size=page_size,
        project_id=project_id,
        status_filter=status_filter,
    )


@router.get("/{endpoint_id}", response_model=EndpointRead)
async def get_endpoint(
    endpoint_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointRead:
    return await EndpointService(session).get(user, endpoint_id)


@router.patch("/{endpoint_id}", response_model=EndpointRead)
async def update_endpoint(
    endpoint_id: UUID,
    payload: EndpointUpdateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointRead:
    return await EndpointService(session).update(user, endpoint_id, payload)


@router.post("/{endpoint_id}/enable", response_model=EndpointRead)
async def enable_endpoint(
    endpoint_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointRead:
    return await EndpointService(session).set_status(user, endpoint_id, EndpointStatus.ACTIVE)


@router.post("/{endpoint_id}/disable", response_model=EndpointRead)
async def disable_endpoint(
    endpoint_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointRead:
    return await EndpointService(session).set_status(user, endpoint_id, EndpointStatus.DISABLED)


@router.post("/{endpoint_id}/rotate-secret", response_model=EndpointSecretRotated)
async def rotate_endpoint_secret(
    endpoint_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> EndpointSecretRotated:
    return await EndpointService(session).rotate_secret(user, endpoint_id)


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_endpoint(
    endpoint_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await EndpointService(session).delete(user, endpoint_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@project_router.post("/parse-curl", response_model=CurlParseResponse)
async def parse_project_curl(
    project_id: UUID,
    payload: CurlParseRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> CurlParseResponse:
    return await EndpointService(session).parse_curl(user, project_id, payload)


@project_router.post("/preview", response_model=RenderedRequest)
async def preview_project_endpoint(
    project_id: UUID,
    payload: EndpointPreviewRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> RenderedRequest:
    return await EndpointService(session).preview(user, project_id, payload)


@project_router.post("/validate")
async def validate_project_endpoint(
    project_id: UUID,
    payload: EndpointValidateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, bool]:
    return await EndpointService(session).validate_config(user, project_id, payload)
