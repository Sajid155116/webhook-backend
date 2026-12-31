from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.deliveries.models import AttemptOutcome, DeliveryStatus


class DeliveryListItem(BaseModel):
    id: UUID
    event_id: UUID
    endpoint_id: UUID
    endpoint_name: str | None = None
    organization_id: UUID
    project_id: UUID
    destination_url: str
    status: DeliveryStatus
    attempt_count: int
    max_attempts: int
    last_http_status: int | None
    last_error_code: str | None
    last_error_message: str | None
    next_retry_at: datetime | None
    last_attempt_at: datetime | None
    created_at: datetime
    configuration_version: int


class DeliveryAttemptRead(BaseModel):
    id: UUID
    delivery_id: UUID
    attempt_number: int
    started_at: datetime
    completed_at: datetime | None
    duration_ms: int | None
    http_method: str
    resolved_url: str
    request_headers: dict[str, Any]
    request_body: str | None
    response_status_code: int | None
    response_headers: dict[str, Any] | None
    response_body: str | None
    error_type: str | None
    error_message: str | None
    outcome: AttemptOutcome
    created_at: datetime


class DeliveryAuditRead(BaseModel):
    id: UUID
    actor: str
    action: str
    previous_state: str | None
    new_state: str | None
    reason: str | None
    metadata: dict[str, Any]
    created_at: datetime


class DeliveryDetail(DeliveryListItem):
    event_payload: dict[str, Any]
    event_type: str
    request_snapshot: dict[str, Any]
    attempts: list[DeliveryAttemptRead]
    audit: list[DeliveryAuditRead]
    idempotency_key: str
    replay_of_delivery_id: UUID | None
    warning: str | None = None


class PaginatedDeliveries(BaseModel):
    items: list[DeliveryListItem]
    total: int
    page: int
    page_size: int


class ReplayRequest(BaseModel):
    endpoint_ids: list[UUID] = Field(min_length=1)


class DeliveryMetrics(BaseModel):
    total_deliveries: int
    successful_deliveries: int
    failed_deliveries: int
    retry_count: int
    unknown_outcomes: int
    average_duration_ms: float | None
    queue_backlog: int
    oldest_pending_created_at: datetime | None
    processing_count: int
