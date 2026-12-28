import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

TechCategory = Literal["language", "frontend", "backend", "database", "cms", "hosting", "service", "other"]
MAX_TECH_ITEMS = 60


class TechItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    category: TechCategory = "other"
    name: str = Field(min_length=1, max_length=80)
    version: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=300)


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    category: str
    url: str
    local_repo: str | None
    operational_signals: str | None
    last_updated: date | None
    goals: str | None
    current_status: str | None
    blockers: str | None
    priority_notes: str | None
    tech_stack: list[TechItem] = []
    is_pipeline: bool
    pipeline_task_name: str | None
    gsc_site_url: str | None
    ga4_property_id: str | None
    created_at: datetime
    updated_at: datetime
    latest_alert_severity: str | None = None
    open_task_count: int = 0

    @field_validator("tech_stack", mode="before")
    @classmethod
    def _no_stack_is_empty(cls, value):
        return value or []


class ProjectUpdate(BaseModel):
    tech_stack: list[TechItem] | None = Field(default=None, max_length=MAX_TECH_ITEMS)
    goals: str | None = None
    current_status: str | None = None
    blockers: str | None = None
    priority_notes: str | None = None


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    status: str
    priority: str
    created_at: datetime
    updated_at: datetime


class TaskWithProjectRead(TaskRead):
    project_name: str
    project_slug: str


class TaskCreate(BaseModel):
    title: str
    status: str = "todo"
    priority: str = "normal"


class TaskUpdate(BaseModel):
    title: str | None = None
    status: str | None = None
    priority: str | None = None


class PipelineSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    synced_at: datetime
    total_articles_written: int | None
    backlog_count: int | None
    blocked_count: int | None
    oldest_backlog_age_days: int | None
    last_published_at: datetime | None
    last_7_runs: list | None
    schedule: dict | None = None
    alert_severity: str | None
    alert_messages: list | None


class TrafficSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    synced_at: datetime
    configured: bool
    clicks: dict | None
    impressions: dict | None
    sessions: dict | None
    alert_severity: str | None
    alert_messages: list | None


class TrafficDayRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    metric_date: date
    clicks: int | None
    impressions: int | None
    ctr: float | None
    avg_position: float | None
    sessions: int | None
    engaged_sessions: int | None


class TrafficRead(BaseModel):
    days: list[TrafficDayRead]
    last_collected_at: datetime | None


class TrafficOverviewItem(BaseModel):
    project_id: uuid.UUID
    slug: str
    name: str
    url: str
    configured: bool
    clicks: dict | None
    impressions: dict | None
    sessions: dict | None
    alert_severity: str | None
    alert_messages: list | None
    last_collected_at: datetime | None
    # Daily clicks for the last 28 days ending at the newest stored day, oldest first; a missing day is null.
    clicks_series: list[int | None] = []


class ProjectDetailRead(ProjectRead):
    traffic_last_collected_at: datetime | None = None
    tasks: list[TaskRead]
    pipeline_snapshots: list[PipelineSnapshotRead]
    traffic_snapshots: list[TrafficSnapshotRead]
