"""sitemap submit requests, GA4 breakdowns, Search Console surfaces

Revision ID: d7e4a1b95c20
Revises: c5d2f8a31b96
Create Date: 2026-11-19 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd7e4a1b95c20'
down_revision: str | None = 'c5d2f8a31b96'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('sitemap_submit_requests',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('project_id', sa.UUID(), nullable=False),
    sa.Column('path', sa.Text(), nullable=False),
    sa.Column('requested_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('requested_by', sa.String(length=255), nullable=True),
    sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.String(length=20), server_default='pending', nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_sitemap_submit_requests_project_id'), 'sitemap_submit_requests', ['project_id'], unique=False)

    op.create_table('ga4_breakdown',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('project_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('metric_date', sa.Date(), nullable=False),
    sa.Column('key', sa.Text(), nullable=False),
    sa.Column('channel', sa.String(length=100), server_default='', nullable=False),
    sa.Column('sessions', sa.Integer(), nullable=False),
    sa.Column('engaged_sessions', sa.Integer(), nullable=False),
    sa.Column('duration_seconds', sa.Float(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'kind', 'metric_date', 'key', 'channel', name='uq_ga4_breakdown_row')
    )
    op.create_index(op.f('ix_ga4_breakdown_project_id'), 'ga4_breakdown', ['project_id'], unique=False)
    op.create_index('ix_ga4_breakdown_project_kind_date', 'ga4_breakdown', ['project_id', 'kind', 'metric_date'], unique=False)

    op.create_table('traffic_surface_daily',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('project_id', sa.UUID(), nullable=False),
    sa.Column('surface', sa.String(length=20), nullable=False),
    sa.Column('metric_date', sa.Date(), nullable=False),
    sa.Column('clicks', sa.Integer(), nullable=False),
    sa.Column('impressions', sa.Integer(), nullable=False),
    sa.Column('ctr', sa.Float(), nullable=True),
    sa.Column('avg_position', sa.Float(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'surface', 'metric_date', name='uq_traffic_surface_daily')
    )
    op.create_index(op.f('ix_traffic_surface_daily_project_id'), 'traffic_surface_daily', ['project_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_traffic_surface_daily_project_id'), table_name='traffic_surface_daily')
    op.drop_table('traffic_surface_daily')
    op.drop_index('ix_ga4_breakdown_project_kind_date', table_name='ga4_breakdown')
    op.drop_index(op.f('ix_ga4_breakdown_project_id'), table_name='ga4_breakdown')
    op.drop_table('ga4_breakdown')
    op.drop_index(op.f('ix_sitemap_submit_requests_project_id'), table_name='sitemap_submit_requests')
    op.drop_table('sitemap_submit_requests')
