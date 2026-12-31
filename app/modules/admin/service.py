from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.schemas import (
    AdminDashboardStats,
    AdminOrganizationDetail,
    AdminUserRead,
    PaginatedUsers,
)
from app.modules.authentication.models import User, UserRole
from app.modules.authentication.repository import UserRepository
from app.modules.endpoints.repository import EndpointRepository
from app.modules.events.models import EventStatus
from app.modules.events.schemas import PaginatedEvents
from app.modules.events.service import EventService
from app.modules.organizations.models import OrganizationStatus
from app.modules.organizations.repository import OrganizationRepository
from app.modules.organizations.schemas import OrganizationRead, PaginatedOrganizations
from app.modules.projects.repository import ProjectRepository
from app.modules.projects.schemas import PaginatedProjects, ProjectDetail, ProjectRead
from app.modules.projects.service import ProjectService


class AdminService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.organizations = OrganizationRepository(session)
        self.users = UserRepository(session)
        self.projects = ProjectRepository(session)
        self.endpoints = EndpointRepository(session)
        self.events = EventService(session)

    async def dashboard(self) -> AdminDashboardStats:
        total_users = int(
            (await self.session.execute(select(func.count()).select_from(User))).scalar_one()
        )
        recent = await self.events.list_for_admin(
            page=1,
            page_size=8,
            organization_id=None,
            project_id=None,
            event_type=None,
            status_filter=None,
            search=None,
        )
        return AdminDashboardStats(
            total_organizations=await self.organizations.count_by_status(),
            active_organizations=await self.organizations.count_by_status(OrganizationStatus.ACTIVE),
            suspended_organizations=await self.organizations.count_by_status(
                OrganizationStatus.SUSPENDED
            ),
            total_users=total_users,
            total_projects=await self.projects.count_all(),
            total_webhook_endpoints=await self.endpoints.count_all(),
            total_webhook_events=await self.events.events.count_all(),
            events_by_status=await self.events.events.counts_by_status(),
            recent_events=[
                {
                    "id": str(item.id),
                    "event_type": item.event_type,
                    "status": item.status.value,
                    "project_name": item.project_name or "",
                    "organization_name": item.organization_name or "",
                    "created_at": item.created_at.isoformat(),
                }
                for item in recent.items
            ],
            delivery_success_rate=None,
            delivery_success_rate_available=False,
        )

    async def list_organizations(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None,
        status_filter: OrganizationStatus | None,
    ) -> PaginatedOrganizations:
        items, total = await self.organizations.list_organizations(
            page=page,
            page_size=page_size,
            search=search,
            status=status_filter,
        )
        return PaginatedOrganizations(
            items=[OrganizationRead.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_organization(self, organization_id: UUID) -> AdminOrganizationDetail:
        organization = await self.organizations.get_by_id(organization_id)
        if organization is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

        owner_result = await self.session.execute(
            select(User).where(
                User.organization_id == organization.id,
                User.role == UserRole.ORGANIZATION_OWNER,
            )
        )
        owner = owner_result.scalars().first()
        user_count = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(User).where(User.organization_id == organization.id)
                )
            ).scalar_one()
        )
        return AdminOrganizationDetail(
            id=organization.id,
            name=organization.name,
            slug=organization.slug,
            status=organization.status,
            created_at=organization.created_at,
            updated_at=organization.updated_at,
            owner_email=owner.email if owner else None,
            owner_name=owner.full_name if owner else None,
            user_count=user_count,
        )

    async def update_organization_status(
        self, organization_id: UUID, new_status: OrganizationStatus
    ) -> AdminOrganizationDetail:
        organization = await self.organizations.get_by_id(organization_id)
        if organization is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
        organization.status = new_status
        await self.session.commit()
        return await self.get_organization(organization_id)

    async def list_users(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None,
        role: UserRole | None,
    ) -> PaginatedUsers:
        users, total = await self.users.list_users(
            page=page, page_size=page_size, search=search, role=role
        )
        items = [
            AdminUserRead(
                id=user.id,
                organization_id=user.organization_id,
                full_name=user.full_name,
                email=user.email,
                role=user.role,
                is_active=user.is_active,
                created_at=user.created_at,
                organization_name=user.organization.name if user.organization else None,
            )
            for user in users
        ]
        return PaginatedUsers(items=items, total=total, page=page, page_size=page_size)

    async def list_projects(
        self,
        *,
        page: int,
        page_size: int,
        search: str | None,
        organization_id: UUID | None,
    ) -> PaginatedProjects:
        items, total = await self.projects.list_all(
            page=page,
            page_size=page_size,
            search=search,
            organization_id=organization_id,
        )
        organization_names: dict[UUID, str] = {}
        reads: list[ProjectRead] = []
        for item in items:
            if item.organization_id not in organization_names:
                organization = await self.organizations.get_by_id(item.organization_id)
                organization_names[item.organization_id] = organization.name if organization else ""
            read = ProjectRead.model_validate(item)
            read.organization_name = organization_names[item.organization_id] or None
            reads.append(read)
        return PaginatedProjects(
            items=reads,
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_project(self, project_id: UUID) -> ProjectDetail:
        project = await self.projects.get_by_id(project_id)
        if project is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
        organization = await self.organizations.get_by_id(project.organization_id)
        detail = await ProjectService(self.session)._detail(project)
        detail.organization_name = organization.name if organization else None
        return detail

    async def list_events(
        self,
        *,
        page: int,
        page_size: int,
        organization_id: UUID | None,
        project_id: UUID | None,
        event_type: str | None,
        status_filter: EventStatus | None,
        search: str | None,
    ) -> PaginatedEvents:
        return await self.events.list_for_admin(
            page=page,
            page_size=page_size,
            organization_id=organization_id,
            project_id=project_id,
            event_type=event_type,
            status_filter=status_filter,
            search=search,
        )
