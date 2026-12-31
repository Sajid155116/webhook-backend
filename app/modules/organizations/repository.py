from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.organizations.models import Organization, OrganizationStatus


class OrganizationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, organization_id: UUID) -> Organization | None:
        result = await self.session.execute(
            select(Organization).where(Organization.id == organization_id)
        )
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Organization | None:
        result = await self.session.execute(select(Organization).where(Organization.slug == slug))
        return result.scalar_one_or_none()

    async def list_organizations(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None = None,
        status: OrganizationStatus | None = None,
    ) -> tuple[list[Organization], int]:
        query = select(Organization)
        count_query = select(func.count()).select_from(Organization)
        if search:
            pattern = f"%{search.lower()}%"
            query = query.where(
                func.lower(Organization.name).like(pattern) | func.lower(Organization.slug).like(pattern)
            )
            count_query = count_query.where(
                func.lower(Organization.name).like(pattern) | func.lower(Organization.slug).like(pattern)
            )
        if status:
            query = query.where(Organization.status == status)
            count_query = count_query.where(Organization.status == status)

        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            query.order_by(Organization.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    async def count_by_status(self, status: OrganizationStatus | None = None) -> int:
        query = select(func.count()).select_from(Organization)
        if status:
            query = query.where(Organization.status == status)
        return int((await self.session.execute(query)).scalar_one())

    def add(self, organization: Organization) -> None:
        self.session.add(organization)
