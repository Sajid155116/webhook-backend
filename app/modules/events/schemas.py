from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.config import get_settings
from app.modules.events.models import EventStatus

EVENT_TYPE_PATTERN = r"^[a-z0-9]+([._-][a-z0-9]+)*$"


class EventIngestRequest(BaseModel):
    event_type: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any]

    @field_validator("event_type")
    @classmethod
    def normalize_event_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        settings = get_settings()
        if len(cleaned) > settings.event_type_max_length:
            raise ValueError("Event type is too long")
        import re

        if not re.fullmatch(EVENT_TYPE_PATTERN, cleaned):
            raise ValueError("Event type contains invalid characters")
        return cleaned


class EventAccepted(BaseModel):
    event_id: UUID
    event_type: str
    status: EventStatus
    created_at: datetime


class EventProjectSummary(BaseModel):
    id: UUID
    name: str
    slug: str


class EventListItem(BaseModel):
    id: UUID
    organization_id: UUID
    project_id: UUID
    event_type: str
    status: EventStatus
    created_at: datetime
    project_name: str | None = None
    organization_name: str | None = None


class EventDetail(EventListItem):
    payload: dict[str, Any]
    updated_at: datetime
    project: EventProjectSummary | None = None


class PaginatedEvents(BaseModel):
    items: list[EventListItem]
    total: int
    page: int
    page_size: int
