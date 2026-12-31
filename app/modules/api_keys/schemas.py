from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("API key name is required")
        return cleaned


class ApiKeyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    project_id: UUID
    name: str
    key_prefix: str
    permissions: list[str]
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    project_name: str | None = None


class ApiKeyCreated(ApiKeyRead):
    api_key: str


class PaginatedApiKeys(BaseModel):
    items: list[ApiKeyRead]
    total: int
    page: int
    page_size: int
