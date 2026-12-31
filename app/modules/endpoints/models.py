import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class EndpointStatus(enum.StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class HttpMethod(enum.StrEnum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


class BodyType(enum.StrEnum):
    NONE = "none"
    JSON = "json"
    RAW = "raw"
    FORM = "form"


class AuthType(enum.StrEnum):
    NONE = "none"
    BEARER = "bearer"
    BASIC = "basic"
    API_KEY_HEADER = "api_key_header"
    API_KEY_QUERY = "api_key_query"


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    url_template: Mapped[str] = mapped_column(String(2048), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    signing_secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[EndpointStatus] = mapped_column(
        Enum(
            EndpointStatus,
            name="endpoint_status",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
        default=EndpointStatus.ACTIVE,
        index=True,
    )
    subscribed_events: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    http_method: Mapped[str] = mapped_column(String(10), nullable=False, default=HttpMethod.POST.value)
    query_params: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    headers: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    body_type: Mapped[str] = mapped_column(String(16), nullable=False, default=BodyType.JSON.value)
    body_template: Mapped[dict | list | str | None] = mapped_column(JSONB, nullable=True)
    auth_type: Mapped[str] = mapped_column(String(32), nullable=False, default=AuthType.NONE.value)
    auth_config_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    follow_redirects: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retry_policy: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    project = relationship("Project")
    versions = relationship("EndpointConfigVersion", back_populates="endpoint")


class EndpointConfigVersion(Base):
    __tablename__ = "endpoint_config_versions"
    __table_args__ = (UniqueConstraint("endpoint_id", "version", name="uq_endpoint_config_versions_endpoint_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    endpoint_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("webhook_endpoints.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    endpoint = relationship("WebhookEndpoint", back_populates="versions")
