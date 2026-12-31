from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.authentication.models import User
from app.modules.endpoints.repository import EndpointRepository
from app.modules.events.repository import EventRepository
from app.modules.organizations.models import Organization, OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import (
    OrganizationRead,
    OrganizationStats,
    OrganizationUpdateRequest,
)
from app.modules.projects.repository import ProjectRepository


class OrganizationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.organizations = OrganizationRepository(session)
        self.projects = ProjectRepository(session)
        self.endpoints = EndpointRepository(session)
        self.events = EventRepository(session)

    async def get_own_organization(self, user: User) -> OrganizationRead:
        organization = await self._require_user_organization(user)
        return OrganizationRead.model_validate(organization)

    async def update_own_organization(
        self, user: User, payload: OrganizationUpdateRequest
    ) -> OrganizationRead:
        organization = await self._require_user_organization(user)
        organization.name = payload.name
        await self.session.commit()
        await self.session.refresh(organization)
        return OrganizationRead.model_validate(organization)

    async def get_own_stats(self, user: User) -> OrganizationStats:
        organization = await self._require_user_organization(user)
        recent_events, _ = await self.events.list_events(
            page=1,
            page_size=5,
            organization_id=organization.id,
        )
        return OrganizationStats(
            organization_name=organization.name,
            status=organization.status,
            project_count=await self.projects.count_for_organization(organization.id),
            endpoint_count=await self.endpoints.count_for_organization(organization.id),
            event_count=await self.events.count_for_organization(organization.id),
            recent_activity=[
                {
                    "id": str(event.id),
                    "event_type": event.event_type,
                    "status": event.status.value,
                    "created_at": event.created_at.isoformat(),
                }
                for event in recent_events
            ],
        )

    async def _require_user_organization(self, user: User) -> Organization:
        if user.organization_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization context is required",
            )
        organization = await self.organizations.get_by_id(user.organization_id)
        if organization is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
        if organization.status != OrganizationStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Organization is suspended",
            )
        return organization

    async def get_for_admin(self, organization_id: UUID) -> Organization:
        organization = await self.organizations.get_by_id(organization_id)
        if organization is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
        return organization
