from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.authentication.models import UserRole
from app.modules.organizations.models import OrganizationStatus
from app.modules.organizations.schemas import OrganizationRead


class AdminDashboardStats(BaseModel):
    total_organizations: int
    active_organizations: int
    suspended_organizations: int
    total_users: int
    total_projects: int
    total_webhook_endpoints: int
    total_webhook_events: int
    events_by_status: dict[str, int]
    recent_events: list[dict[str, str]]
    delivery_success_rate: float | None
    delivery_success_rate_available: bool


class AdminUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    full_name: str
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime
    organization_name: str | None = None


class PaginatedUsers(BaseModel):
    items: list[AdminUserRead]
    total: int
    page: int
    page_size: int


class AdminOrganizationDetail(OrganizationRead):
    owner_email: str | None = None
    owner_name: str | None = None
    user_count: int
    status: OrganizationStatus
