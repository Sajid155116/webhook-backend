from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.endpoints.models import AuthType, BodyType, EndpointStatus, HttpMethod


class KeyValueItem(BaseModel):
    enabled: bool = True
    key: str = ""
    value: str = ""
    description: str = ""
    sensitive: bool = False
    configured: bool | None = None


class EndpointCreateRequest(BaseModel):
    project_id: UUID
    name: str = Field(min_length=2, max_length=255)
    url: str | None = Field(default=None, max_length=2048)
    url_template: str | None = Field(default=None, max_length=2048)
    description: str | None = Field(default=None, max_length=2000)
    subscribed_events: list[str] = Field(default_factory=list)
    http_method: HttpMethod = HttpMethod.POST
    query_params: list[KeyValueItem] = Field(default_factory=list)
    headers: list[KeyValueItem] | None = None
    body_type: BodyType = BodyType.JSON
    body_template: Any = None
    auth_type: AuthType = AuthType.NONE
    auth_config: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int | None = None
    follow_redirects: bool = False

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Endpoint name is required")
        return cleaned

    @field_validator("subscribed_events")
    @classmethod
    def validate_event_types(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            event_type = item.strip().lower()
            if not event_type:
                continue
            if len(event_type) > 128:
                raise ValueError("Event type is too long")
            cleaned.append(event_type)
        return list(dict.fromkeys(cleaned))

    @model_validator(mode="after")
    def require_url(self) -> "EndpointCreateRequest":
        if not (self.url_template or self.url):
            raise ValueError("Destination URL is required")
        return self


class EndpointUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    url: str | None = Field(default=None, max_length=2048)
    url_template: str | None = Field(default=None, max_length=2048)
    description: str | None = Field(default=None, max_length=2000)
    subscribed_events: list[str] | None = None
    http_method: HttpMethod | None = None
    query_params: list[KeyValueItem] | None = None
    headers: list[KeyValueItem] | None = None
    body_type: BodyType | None = None
    body_template: Any = None
    auth_type: AuthType | None = None
    auth_config: dict[str, Any] | None = None
    timeout_seconds: int | None = None
    follow_redirects: bool | None = None
    enabled: bool | None = None

    @field_validator("subscribed_events")
    @classmethod
    def validate_event_types(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return EndpointCreateRequest.validate_event_types(value)


class EndpointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    project_id: UUID
    name: str
    url: str
    url_template: str
    description: str | None
    status: EndpointStatus
    subscribed_events: list[str]
    http_method: str
    query_params: list[dict[str, Any]]
    headers: list[dict[str, Any]]
    body_type: str
    body_template: Any
    auth_type: str
    auth_config: dict[str, Any]
    timeout_seconds: int
    follow_redirects: bool
    config_version: int
    created_at: datetime
    updated_at: datetime


class EndpointCreated(EndpointRead):
    signing_secret: str


class EndpointSecretRotated(BaseModel):
    id: UUID
    signing_secret: str


class PaginatedEndpoints(BaseModel):
    items: list[EndpointRead]
    total: int
    page: int
    page_size: int


class CurlParseRequest(BaseModel):
    command: str = Field(min_length=4, max_length=20000)


class CurlParseResponse(BaseModel):
    http_method: str
    url: str
    url_template: str
    query_params: list[dict[str, Any]]
    headers: list[dict[str, Any]]
    body_type: str
    body_template: Any
    auth_type: str
    auth_config: dict[str, Any]
    follow_redirects: bool = False
    warnings: list[str]


class SampleEvent(BaseModel):
    id: str = "evt_preview"
    type: str = "order.created"
    timestamp: str = "2026-12-30T10:00:00Z"
    data: dict[str, Any] = Field(default_factory=dict)


class EndpointPreviewRequest(BaseModel):
    endpoint_id: UUID | None = None
    event_id: UUID | None = None
    event: SampleEvent | None = None
    config: dict[str, Any] | None = None


class EndpointValidateRequest(BaseModel):
    config: dict[str, Any]


class RenderedRequest(BaseModel):
    http_method: str
    url: str
    query_params: list[dict[str, Any]]
    headers: list[dict[str, Any]]
    body: Any
    content_type: str | None
    timeout_seconds: int
    follow_redirects: bool
