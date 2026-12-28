import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.sync import PublishSchedule

Time = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class ScheduleChangeCreate(BaseModel):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    times: list[Time] = Field(min_length=1, max_length=3)


class ScheduleVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    observed_at: datetime
    days: list[int]
    times: list[str]
    mode: str
    per_run: int


class ScheduleChangeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    days: list[int]
    times: list[str]
    status: str
    requested_at: datetime
    done_at: datetime | None
    error: str | None


class ScheduleRead(BaseModel):
    current: PublishSchedule | None
    history: list[ScheduleVersionRead]
    changes: list[ScheduleChangeRead]


class AgentChange(BaseModel):
    id: uuid.UUID
    slug: str
    days: list[int]
    times: list[str]


class AgentResult(BaseModel):
    status: Literal["applied", "failed"]
    error: str | None = Field(default=None, max_length=500)
