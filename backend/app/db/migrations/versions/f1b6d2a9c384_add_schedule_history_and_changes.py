"""add publishing schedule history and requested changes

Revision ID: f1b6d2a9c384
Revises: e8a1c4d70b52
Create Date: 2026-12-28

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f1b6d2a9c384"
down_revision = "e8a1c4d70b52"
branch_labels = None
depends_on = None


def _common() -> list:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("days", postgresql.JSONB(), nullable=False),
        sa.Column("times", postgresql.JSONB(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "schedule_versions",
        *_common(),
        sa.Column("observed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("per_run", sa.Integer(), nullable=False),
    )
    op.create_table(
        "schedule_changes",
        *_common(),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("requested_by", sa.String(320), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
    )
    op.create_index("ix_schedule_versions_project_id", "schedule_versions", ["project_id"])
    op.create_index("ix_schedule_changes_project_id", "schedule_changes", ["project_id"])


def downgrade() -> None:
    op.drop_table("schedule_changes")
    op.drop_table("schedule_versions")
