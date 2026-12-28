from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class PortfolioSyncItem(BaseModel):
    slug: str
    name: str
    category: str
    url: str
    local_repo: str | None = None
    operational_signals: str | None = None
    last_updated: str | None = None
    goals: str | None = None
    current_status: str | None = None
    blockers: str | None = None
    priority_notes: str | None = None


class PublishSchedule(BaseModel):
    """When a pipeline publishes, as worked out on the publishing machine. Days are Monday=0 to Sunday=6."""

    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    times: list[str] = []
    mode: Literal["next", "dated"] = "next"
    per_run: int = Field(default=1, ge=1)
    # Limits set by the task's script; a requested change must stay inside them.
    gate: list[int] | None = None
    earliest: str | None = None
    # Articles published in each of the last 12 seven-day windows, oldest first.
    weekly: list[int] | None = None
    queue_ends_on: date | None = None


class PipelineMetrics(BaseModel):
    schedule: PublishSchedule | None = None
    total_articles_written: int | None = None
    backlog_count: int | None = None
    blocked_count: int | None = None
    oldest_backlog_age_days: int | None = None
    last_published_at: str | None = None
    last_7_runs: list[dict] = []


class PipelineSyncItem(BaseModel):
    # Older sync_to_hub.py versions also send traffic*, gsc_site_url and
    # ga4_property_id; pydantic ignores unknown fields, so they are dropped.
    slug: str
    name: str
    url: str
    metrics: PipelineMetrics
    pipeline_alert_severity: str
    pipeline_alert_messages: list[dict] = []


class SyncPayload(BaseModel):
    portfolio: list[PortfolioSyncItem] = []
    pipelines: list[PipelineSyncItem] = []
