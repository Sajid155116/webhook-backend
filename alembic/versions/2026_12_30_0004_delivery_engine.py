"""add delivery engine tables and outbox claiming

Revision ID: 2026_12_30_0004
Revises: 2026_12_30_0003
Create Date: 2026-12-30 18:20:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2026_12_30_0004"
down_revision: Union[str, None] = "2026_12_30_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

delivery_status = postgresql.ENUM(
    "pending",
    "queued",
    "processing",
    "retry_scheduled",
    "succeeded",
    "failed",
    "unknown",
    "cancelled",
    name="delivery_status",
    create_type=False,
)
attempt_outcome = postgresql.ENUM(
    "succeeded",
    "retryable_failure",
    "permanent_failure",
    "unknown",
    name="attempt_outcome",
    create_type=False,
)


def upgrade() -> None:
    delivery_status.create(op.get_bind(), checkfirst=True)
    attempt_outcome.create(op.get_bind(), checkfirst=True)
    op.execute("ALTER TYPE outbox_status ADD VALUE IF NOT EXISTS 'claimed'")

    op.add_column(
        "webhook_endpoints",
        sa.Column(
            "retry_policy",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(
                '\'{"max_attempts": 5, "initial_delay_seconds": 5, "multiplier": 2, "max_delay_seconds": 900, "jitter_ratio": 0.2, "retryable_status_codes": [408, 425, 429, 500, 502, 503, 504]}\'::jsonb'
            ),
        ),
    )

    op.create_table(
        "deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("endpoint_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", delivery_status, nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("replay_of_delivery_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("retry_policy", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_http_status", sa.Integer(), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_message", sa.Text(), nullable=True),
        sa.Column("configuration_version", sa.Integer(), nullable=False),
        sa.Column("request_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["endpoint_id"], ["webhook_endpoints.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["replay_of_delivery_id"], ["deliveries.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("event_id", "endpoint_id", "generation", name="uq_deliveries_event_endpoint_generation"),
    )
    op.create_index("ix_deliveries_event_id", "deliveries", ["event_id"])
    op.create_index("ix_deliveries_endpoint_id", "deliveries", ["endpoint_id"])
    op.create_index("ix_deliveries_organization_id", "deliveries", ["organization_id"])
    op.create_index("ix_deliveries_project_id", "deliveries", ["project_id"])
    op.create_index("ix_deliveries_status", "deliveries", ["status"])
    op.create_index("ix_deliveries_next_retry_at", "deliveries", ["next_retry_at"])
    op.create_index("ix_deliveries_created_at", "deliveries", ["created_at"])
    op.create_index("ix_deliveries_status_next_retry_at", "deliveries", ["status", "next_retry_at"])
    op.create_index("ix_deliveries_org_created_at", "deliveries", ["organization_id", "created_at"])
    op.create_index("ix_deliveries_project_created_at", "deliveries", ["project_id", "created_at"])

    op.create_table(
        "delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("delivery_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("http_method", sa.String(length=10), nullable=False),
        sa.Column("resolved_url", sa.String(length=2048), nullable=False),
        sa.Column("request_headers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("request_body", sa.Text(), nullable=True),
        sa.Column("response_status_code", sa.Integer(), nullable=True),
        sa.Column("response_headers", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("response_body", sa.Text(), nullable=True),
        sa.Column("error_type", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("outcome", attempt_outcome, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["delivery_id"], ["deliveries.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("delivery_id", "attempt_number", name="uq_delivery_attempts_delivery_number"),
    )
    op.create_index("ix_delivery_attempts_delivery_id", "delivery_attempts", ["delivery_id"])

    op.create_table(
        "delivery_audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("delivery_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("previous_state", sa.String(length=32), nullable=True),
        sa.Column("new_state", sa.String(length=32), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["delivery_id"], ["deliveries.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_delivery_audit_logs_delivery_id", "delivery_audit_logs", ["delivery_id"])
    op.create_index("ix_delivery_audit_logs_event_id", "delivery_audit_logs", ["event_id"])
    op.create_index("ix_delivery_audit_logs_organization_id", "delivery_audit_logs", ["organization_id"])
    op.create_index("ix_delivery_audit_logs_project_id", "delivery_audit_logs", ["project_id"])

    op.drop_constraint("uq_outbox_events_event_id", "outbox_events", type_="unique")
    op.drop_index("ix_outbox_events_event_id", table_name="outbox_events")
    op.create_index("ix_outbox_events_event_id", "outbox_events", ["event_id"], unique=False)
    op.add_column("outbox_events", sa.Column("delivery_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(
        "outbox_events",
        sa.Column("job_type", sa.String(length=32), nullable=False, server_default="event"),
    )
    op.add_column("outbox_events", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("outbox_events", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("outbox_events", sa.Column("last_error", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_outbox_events_delivery_id",
        "outbox_events",
        "deliveries",
        ["delivery_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_outbox_events_delivery_id", "outbox_events", ["delivery_id"])
    op.create_index("ix_outbox_events_status_created_at", "outbox_events", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_outbox_events_status_created_at", table_name="outbox_events")
    op.drop_index("ix_outbox_events_delivery_id", table_name="outbox_events")
    op.drop_constraint("fk_outbox_events_delivery_id", "outbox_events", type_="foreignkey")
    op.drop_column("outbox_events", "last_error")
    op.drop_column("outbox_events", "lease_expires_at")
    op.drop_column("outbox_events", "claimed_at")
    op.drop_column("outbox_events", "job_type")
    op.drop_column("outbox_events", "delivery_id")
    op.drop_index("ix_outbox_events_event_id", table_name="outbox_events")
    op.create_index("ix_outbox_events_event_id", "outbox_events", ["event_id"], unique=True)
    op.create_unique_constraint("uq_outbox_events_event_id", "outbox_events", ["event_id"])

    op.drop_table("delivery_audit_logs")
    op.drop_table("delivery_attempts")
    op.drop_table("deliveries")
    op.drop_column("webhook_endpoints", "retry_policy")
    attempt_outcome.drop(op.get_bind(), checkfirst=True)
    delivery_status.drop(op.get_bind(), checkfirst=True)
