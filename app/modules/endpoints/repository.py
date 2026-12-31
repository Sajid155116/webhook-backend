from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.endpoints.models import EndpointStatus, WebhookEndpoint


class EndpointRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, endpoint_id: UUID) -> WebhookEndpoint | None:
        result = await self.session.execute(select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id))
        return result.scalar_one_or_none()

    async def list_for_organization(
        self,
        organization_id: UUID,
        *,
        page: int,
        page_size: int,
        project_id: UUID | None = None,
        status: EndpointStatus | None = None,
    ) -> tuple[list[WebhookEndpoint], int]:
        filters = [
            WebhookEndpoint.organization_id == organization_id,
            WebhookEndpoint.deleted_at.is_(None),
        ]
        if project_id:
            filters.append(WebhookEndpoint.project_id == project_id)
        if status:
            filters.append(WebhookEndpoint.status == status)

        count_query = select(func.count()).select_from(WebhookEndpoint).where(*filters)
        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(
            select(WebhookEndpoint)
            .where(*filters)
            .order_by(WebhookEndpoint.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    async def count_for_organization(self, organization_id: UUID) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(WebhookEndpoint)
            .where(
                WebhookEndpoint.organization_id == organization_id,
                WebhookEndpoint.deleted_at.is_(None),
            )
        )
        return int(result.scalar_one())

    async def count_all(self) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(WebhookEndpoint).where(WebhookEndpoint.deleted_at.is_(None))
        )
        return int(result.scalar_one())

    def add(self, endpoint: WebhookEndpoint) -> None:
        self.session.add(endpoint)
