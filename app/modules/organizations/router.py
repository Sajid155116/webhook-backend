from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.organizations.schemas import (
    OrganizationRead,
    OrganizationStats,
    OrganizationUpdateRequest,
)
from app.modules.organizations.service import OrganizationService

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/me", response_model=OrganizationRead)
async def get_my_organization(
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationRead:
    return await OrganizationService(session).get_own_organization(user)


@router.patch("/me", response_model=OrganizationRead)
async def update_my_organization(
    payload: OrganizationUpdateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationRead:
    return await OrganizationService(session).update_own_organization(user, payload)


@router.get("/me/stats", response_model=OrganizationStats)
async def get_my_organization_stats(
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> OrganizationStats:
    return await OrganizationService(session).get_own_stats(user)
