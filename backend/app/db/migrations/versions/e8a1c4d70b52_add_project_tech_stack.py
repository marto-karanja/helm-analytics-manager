"""add project tech stack and pipeline publish schedule

Revision ID: e8a1c4d70b52
Revises: d7e4a1b95c20
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e8a1c4d70b52"
down_revision = "d7e4a1b95c20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("tech_stack", postgresql.JSONB(), nullable=True))
    op.add_column("pipeline_snapshots", sa.Column("schedule", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("pipeline_snapshots", "schedule")
    op.drop_column("projects", "tech_stack")
