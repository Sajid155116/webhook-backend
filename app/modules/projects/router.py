from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_organization_owner
from app.database.session import get_db_session
from app.modules.authentication.models import User
from app.modules.projects.models import ProjectEnvironment, ProjectStatus
from app.modules.projects.schemas import (
    PaginatedProjects,
    ProjectCreateRequest,
    ProjectDetail,
    ProjectRead,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectRead, status_code=201)
async def create_project(
    payload: ProjectCreateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectRead:
    return await ProjectService(session).create(user, payload)


@router.get("", response_model=PaginatedProjects)
async def list_projects(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=255),
    status_filter: ProjectStatus | None = Query(default=None, alias="status"),
    environment: ProjectEnvironment | None = Query(default=None),
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedProjects:
    return await ProjectService(session).list(
        user,
        page=page,
        page_size=page_size,
        search=search,
        status_filter=status_filter,
        environment=environment,
    )


@router.get("/{project_id}", response_model=ProjectDetail)
async def get_project(
    project_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectDetail:
    return await ProjectService(session).get(user, project_id)


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: UUID,
    payload: ProjectUpdateRequest,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectRead:
    return await ProjectService(session).update(user, project_id, payload)


@router.post("/{project_id}/archive", response_model=ProjectRead)
async def archive_project(
    project_id: UUID,
    user: User = Depends(require_organization_owner),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectRead:
    return await ProjectService(session).archive(user, project_id)
