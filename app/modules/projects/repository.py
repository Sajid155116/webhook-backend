from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.projects.models import Project, ProjectEnvironment, ProjectStatus


class ProjectRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, project_id: UUID) -> Project | None:
        result = await self.session.execute(select(Project).where(Project.id == project_id))
        return result.scalar_one_or_none()

    async def get_by_org_and_slug(self, organization_id: UUID, slug: str) -> Project | None:
        result = await self.session.execute(
            select(Project).where(Project.organization_id == organization_id, Project.slug == slug)
        )
        return result.scalar_one_or_none()

    async def list_for_organization(
        self,
        organization_id: UUID,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
        status: ProjectStatus | None = None,
        environment: ProjectEnvironment | None = None,
    ) -> tuple[list[Project], int]:
        query = select(Project).where(Project.organization_id == organization_id)
        count_query = select(func.count()).select_from(Project).where(Project.organization_id == organization_id)
        if search:
            pattern = f"%{search.lower()}%"
            search_filter = func.lower(Project.name).like(pattern) | func.lower(Project.slug).like(pattern)
            query = query.where(search_filter)
            count_query = count_query.where(search_filter)
        if status:
            query = query.where(Project.status == status)
            count_query = count_query.where(Project.status == status)
        if environment:
            query = query.where(Project.environment == environment)
            count_query = count_query.where(Project.environment == environment)

        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            query.order_by(Project.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return list(result.scalars().all()), total

    async def list_all(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
        organization_id: UUID | None = None,
    ) -> tuple[list[Project], int]:
        query = select(Project)
        count_query = select(func.count()).select_from(Project)
        if organization_id:
            query = query.where(Project.organization_id == organization_id)
            count_query = count_query.where(Project.organization_id == organization_id)
        if search:
            pattern = f"%{search.lower()}%"
            search_filter = func.lower(Project.name).like(pattern) | func.lower(Project.slug).like(pattern)
            query = query.where(search_filter)
            count_query = count_query.where(search_filter)
        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            query.order_by(Project.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return list(result.scalars().all()), total

    async def count_for_organization(self, organization_id: UUID) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(Project).where(Project.organization_id == organization_id)
        )
        return int(result.scalar_one())

    async def count_all(self) -> int:
        result = await self.session.execute(select(func.count()).select_from(Project))
        return int(result.scalar_one())

    def add(self, project: Project) -> None:
        self.session.add(project)
