from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.api_keys.schemas import ApiKeyCreated, ApiKeyCreateRequest, ApiKeyRead, PaginatedApiKeys
from app.modules.api_keys.service import ApiKeyService
from app.modules.authentication.models import User

router = APIRouter(tags=["api-keys"])


@router.post("/projects/{project_id}/api-keys", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    project_id: UUID,
    payload: ApiKeyCreateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ApiKeyCreated:
    return await ApiKeyService(session).create(user, project_id, payload)


@router.get("/api-keys", response_model=PaginatedApiKeys)
async def list_api_keys(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    project_id: UUID | None = Query(default=None),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedApiKeys:
    return await ApiKeyService(session).list(user, page=page, page_size=page_size, project_id=project_id)


@router.post("/api-keys/{key_id}/revoke", response_model=ApiKeyRead)
async def revoke_api_key(
    key_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ApiKeyRead:
    return await ApiKeyService(session).revoke(user, key_id)
