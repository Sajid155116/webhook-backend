from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.organizations.models import OrganizationStatus


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    status: OrganizationStatus


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    status: OrganizationStatus
    created_at: datetime
    updated_at: datetime


class OrganizationUpdateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Organization name is required")
        return cleaned


class OrganizationStats(BaseModel):
    organization_name: str
    status: OrganizationStatus
    project_count: int
    endpoint_count: int
    event_count: int
    recent_activity: list[dict[str, str]]


class OrganizationStatusUpdateRequest(BaseModel):
    status: OrganizationStatus


class PaginatedOrganizations(BaseModel):
    items: list[OrganizationRead]
    total: int
    page: int
    page_size: int
