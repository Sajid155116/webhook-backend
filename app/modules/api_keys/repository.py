from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.api_keys.models import ApiKey


class ApiKeyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, key_id: UUID) -> ApiKey | None:
        result = await self.session.execute(
            select(ApiKey).options(selectinload(ApiKey.project)).where(ApiKey.id == key_id)
        )
        return result.scalar_one_or_none()

    async def get_by_hash(self, key_hash: str) -> ApiKey | None:
        result = await self.session.execute(
            select(ApiKey).options(selectinload(ApiKey.project)).where(ApiKey.key_hash == key_hash)
        )
        return result.scalar_one_or_none()

    async def list_for_organization(
        self,
        organization_id: UUID,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None = None,
    ) -> tuple[list[ApiKey], int]:
        filters = [ApiKey.organization_id == organization_id]
        if project_id:
            filters.append(ApiKey.project_id == project_id)
        total = int(
            (await self.session.execute(select(func.count()).select_from(ApiKey).where(*filters))).scalar_one()
        )
        result = await self.session.execute(
            select(ApiKey)
            .options(selectinload(ApiKey.project))
            .where(*filters)
            .order_by(ApiKey.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    def add(self, api_key: ApiKey) -> None:
        self.session.add(api_key)
