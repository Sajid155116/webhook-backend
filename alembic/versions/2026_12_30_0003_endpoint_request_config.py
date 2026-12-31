"""add webhook endpoint request builder configuration

Revision ID: 2026_12_30_0003
Revises: 2026_12_30_0002
Create Date: 2026-12-30 17:30:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2026_12_30_0003"
down_revision: Union[str, None] = "2026_12_30_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_BODY = """{"id": "{{event.id}}", "type": "{{event.type}}", "timestamp": "{{event.timestamp}}", "data": "{{event.data}}"}"""
DEFAULT_HEADERS = """[{"enabled": true, "key": "Content-Type", "value": "application/json", "description": "", "sensitive": false}]"""


def upgrade() -> None:
    op.add_column("webhook_endpoints", sa.Column("url_template", sa.String(length=2048), nullable=True))
    op.add_column("webhook_endpoints", sa.Column("http_method", sa.String(length=10), nullable=False, server_default="POST"))
    op.add_column(
        "webhook_endpoints",
        sa.Column("query_params", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column(
        "webhook_endpoints",
        sa.Column(
            "headers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(f"'{DEFAULT_HEADERS}'::jsonb"),
        ),
    )
    op.add_column("webhook_endpoints", sa.Column("body_type", sa.String(length=16), nullable=False, server_default="json"))
    op.add_column(
        "webhook_endpoints",
        sa.Column(
            "body_template",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default=sa.text(f"'{DEFAULT_BODY}'::jsonb"),
        ),
    )
    op.add_column("webhook_endpoints", sa.Column("auth_type", sa.String(length=32), nullable=False, server_default="none"))
    op.add_column("webhook_endpoints", sa.Column("auth_config_encrypted", sa.Text(), nullable=True))
    op.add_column("webhook_endpoints", sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("webhook_endpoints", sa.Column("follow_redirects", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("webhook_endpoints", sa.Column("config_version", sa.Integer(), nullable=False, server_default="1"))

    op.execute("UPDATE webhook_endpoints SET url_template = url WHERE url_template IS NULL")
    op.alter_column("webhook_endpoints", "url_template", nullable=False)

    op.create_table(
        "endpoint_config_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("endpoint_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["endpoint_id"], ["webhook_endpoints.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("endpoint_id", "version", name="uq_endpoint_config_versions_endpoint_version"),
    )
    op.create_index("ix_endpoint_config_versions_endpoint_id", "endpoint_config_versions", ["endpoint_id"])
    op.create_index("ix_endpoint_config_versions_organization_id", "endpoint_config_versions", ["organization_id"])
    op.create_index("ix_endpoint_config_versions_project_id", "endpoint_config_versions", ["project_id"])

    op.execute(
        """
        INSERT INTO endpoint_config_versions (id, endpoint_id, organization_id, project_id, version, config)
        SELECT gen_random_uuid(), id, organization_id, project_id, 1,
               jsonb_build_object(
                 'url_template', url_template,
                 'http_method', http_method,
                 'query_params', query_params,
                 'headers', headers,
                 'body_type', body_type,
                 'body_template', body_template,
                 'auth_type', auth_type,
                 'auth_config_encrypted', auth_config_encrypted,
                 'timeout_seconds', timeout_seconds,
                 'follow_redirects', follow_redirects,
                 'status', status,
                 'subscribed_events', subscribed_events,
                 'config_version', 1
               )
        FROM webhook_endpoints
        """
    )


def downgrade() -> None:
    op.drop_index("ix_endpoint_config_versions_project_id", table_name="endpoint_config_versions")
    op.drop_index("ix_endpoint_config_versions_organization_id", table_name="endpoint_config_versions")
    op.drop_index("ix_endpoint_config_versions_endpoint_id", table_name="endpoint_config_versions")
    op.drop_table("endpoint_config_versions")
    op.drop_column("webhook_endpoints", "config_version")
    op.drop_column("webhook_endpoints", "follow_redirects")
    op.drop_column("webhook_endpoints", "timeout_seconds")
    op.drop_column("webhook_endpoints", "auth_config_encrypted")
    op.drop_column("webhook_endpoints", "auth_type")
    op.drop_column("webhook_endpoints", "body_template")
    op.drop_column("webhook_endpoints", "body_type")
    op.drop_column("webhook_endpoints", "headers")
    op.drop_column("webhook_endpoints", "query_params")
    op.drop_column("webhook_endpoints", "http_method")
    op.drop_column("webhook_endpoints", "url_template")
