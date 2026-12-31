from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_platform_admin
from app.database.session import get_db_session
from app.modules.admin.schemas import AdminDashboardStats, AdminOrganizationDetail, PaginatedUsers
from app.modules.admin.service import AdminService
from app.modules.authentication.models import User, UserRole
from app.modules.events.models import EventStatus
from app.modules.events.schemas import PaginatedEvents
from app.modules.organizations.models import OrganizationStatus
from app.modules.organizations.schemas import (
    OrganizationStatusUpdateRequest,
    PaginatedOrganizations,
)
from app.modules.projects.schemas import PaginatedProjects, ProjectDetail

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/dashboard", response_model=AdminDashboardStats)
async def admin_dashboard(
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminDashboardStats:
    return await AdminService(session).dashboard()


@router.get("/organizations", response_model=PaginatedOrganizations)
async def list_organizations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    status_filter: OrganizationStatus | None = Query(default=None, alias="status"),
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedOrganizations:
    return await AdminService(session).list_organizations(
        page=page,
        page_size=page_size,
        search=search,
        status_filter=status_filter,
    )


@router.get("/organizations/{organization_id}", response_model=AdminOrganizationDetail)
async def get_organization(
    organization_id: UUID,
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminOrganizationDetail:
    return await AdminService(session).get_organization(organization_id)


@router.patch("/organizations/{organization_id}/status", response_model=AdminOrganizationDetail)
async def update_organization_status(
    organization_id: UUID,
    payload: OrganizationStatusUpdateRequest,
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminOrganizationDetail:
    return await AdminService(session).update_organization_status(organization_id, payload.status)


@router.get("/users", response_model=PaginatedUsers)
async def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    role: UserRole | None = Query(default=None),
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedUsers:
    return await AdminService(session).list_users(
        page=page,
        page_size=page_size,
        search=search,
        role=role,
    )


@router.get("/projects", response_model=PaginatedProjects)
async def list_projects(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    organization_id: UUID | None = Query(default=None),
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedProjects:
    return await AdminService(session).list_projects(
        page=page,
        page_size=page_size,
        search=search,
        organization_id=organization_id,
    )


@router.get("/projects/{project_id}", response_model=ProjectDetail)
async def get_project(
    project_id: UUID,
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectDetail:
    return await AdminService(session).get_project(project_id)


@router.get("/events", response_model=PaginatedEvents)
async def list_events(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    organization_id: UUID | None = Query(default=None),
    project_id: UUID | None = Query(default=None),
    event_type: str | None = Query(default=None, max_length=128),
    status_filter: EventStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=255),
    _: User = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedEvents:
    return await AdminService(session).list_events(
        page=page,
        page_size=page_size,
        organization_id=organization_id,
        project_id=project_id,
        event_type=event_type,
        status_filter=status_filter,
        search=search,
    )
