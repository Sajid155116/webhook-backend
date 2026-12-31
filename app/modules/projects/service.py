from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.slugs import slugify
from app.core.tenancy import get_owned_project
from app.modules.authentication.models import User
from app.modules.endpoints.models import WebhookEndpoint
from app.modules.events.models import Event
from app.modules.projects.models import Project, ProjectEnvironment, ProjectStatus
from app.modules.projects.repository import ProjectRepository
from app.modules.projects.schemas import (
    PaginatedProjects,
    ProjectCreateRequest,
    ProjectDetail,
    ProjectRead,
    ProjectUpdateRequest,
)


class ProjectService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.projects = ProjectRepository(session)

    async def create(self, user: User, payload: ProjectCreateRequest) -> ProjectRead:
        organization_id = self._organization_id(user)
        project = Project(
            organization_id=organization_id,
            name=payload.name,
            slug=await self._unique_slug(organization_id, payload.name),
            description=payload.description,
            environment=payload.environment,
            status=ProjectStatus.ACTIVE,
        )
        self.projects.add(project)
        await self.session.commit()
        await self.session.refresh(project)
        return ProjectRead.model_validate(project)

    async def list(
        self,
        user: User,
        *,
        page: int,
        page_size: int,
        search: str | None,
        status_filter: ProjectStatus | None,
        environment: ProjectEnvironment | None,
    ) -> PaginatedProjects:
        items, total = await self.projects.list_for_organization(
            self._organization_id(user),
            page=page,
            page_size=page_size,
            search=search,
            status=status_filter,
            environment=environment,
        )
        return PaginatedProjects(
            items=[ProjectRead.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get(self, user: User, project_id: UUID) -> ProjectDetail:
        project = await get_owned_project(self.session, user, project_id)
        return await self._detail(project)

    async def update(self, user: User, project_id: UUID, payload: ProjectUpdateRequest) -> ProjectRead:
        project = await get_owned_project(self.session, user, project_id)
        if project.status == ProjectStatus.ARCHIVED:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived projects cannot be updated")
        if payload.name is not None and payload.name != project.name:
            project.name = payload.name
            project.slug = await self._unique_slug(project.organization_id, payload.name, exclude_id=project.id)
        if payload.description is not None:
            project.description = payload.description.strip() or None
        if payload.environment is not None:
            project.environment = payload.environment
        await self.session.commit()
        await self.session.refresh(project)
        return ProjectRead.model_validate(project)

    async def archive(self, user: User, project_id: UUID) -> ProjectRead:
        project = await get_owned_project(self.session, user, project_id)
        project.status = ProjectStatus.ARCHIVED
        await self.session.commit()
        await self.session.refresh(project)
        return ProjectRead.model_validate(project)

    async def _detail(self, project: Project) -> ProjectDetail:
        endpoint_count = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(WebhookEndpoint)
                    .where(
                        WebhookEndpoint.project_id == project.id,
                        WebhookEndpoint.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        event_count = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(Event).where(Event.project_id == project.id)
                )
            ).scalar_one()
        )
        return ProjectDetail(
            **ProjectRead.model_validate(project).model_dump(),
            endpoint_count=endpoint_count,
            event_count=event_count,
        )

    async def _unique_slug(
        self, organization_id: UUID, name: str, exclude_id: UUID | None = None
    ) -> str:
        base = slugify(name, fallback="project")
        slug = base
        suffix = 2
        while True:
            existing = await self.projects.get_by_org_and_slug(organization_id, slug)
            if existing is None or existing.id == exclude_id:
                return slug
            slug = f"{base}-{suffix}"
            suffix += 1

    def _organization_id(self, user: User) -> UUID:
        if user.organization_id is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Organization context is required")
        return user.organization_id
