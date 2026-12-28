"""Publishing schedules: what the PC runs, what it ran before, and changes asked for from the web.

The server never reaches into the PC. A change is stored as `pending` until the owner runs the apply script there.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import verify_sync_token
from app.core.users import current_active_user
from app.db.session import get_async_session
from app.models.project import PipelineSnapshot, Project, ScheduleChange, ScheduleVersion
from app.models.user import User
from app.schemas.schedule import AgentChange, AgentResult, ScheduleChangeCreate, ScheduleChangeRead, ScheduleRead

router = APIRouter(dependencies=[Depends(current_active_user)])
agent_router = APIRouter(dependencies=[Depends(verify_sync_token)])

HISTORY_LIMIT = 50


async def record_schedule(session: AsyncSession, project_id: uuid.UUID, schedule: dict) -> None:
    latest = await session.scalar(
        select(ScheduleVersion)
        .where(ScheduleVersion.project_id == project_id)
        .order_by(ScheduleVersion.observed_at.desc())
        .limit(1)
    )
    fields = {key: schedule[key] for key in ("days", "times", "mode", "per_run")}
    if latest is None or any(getattr(latest, key) != value for key, value in fields.items()):
        session.add(ScheduleVersion(project_id=project_id, **fields))


async def _project(session: AsyncSession, project_id: uuid.UUID, user: User) -> Project:
    project = await session.scalar(select(Project).where(Project.id == project_id, Project.is_demo == user.is_demo))
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


async def _current(session: AsyncSession, project_id: uuid.UUID) -> dict | None:
    return await session.scalar(
        select(PipelineSnapshot.schedule)
        .where(PipelineSnapshot.project_id == project_id)
        .order_by(PipelineSnapshot.synced_at.desc())
        .limit(1)
    )


@router.get("/projects/{project_id}/schedule", response_model=ScheduleRead)
async def read_schedule(
    project_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
) -> dict:
    await _project(session, project_id, user)
    history = await session.scalars(
        select(ScheduleVersion)
        .where(ScheduleVersion.project_id == project_id)
        .order_by(ScheduleVersion.observed_at.desc())
        .limit(HISTORY_LIMIT)
    )
    changes = await session.scalars(
        select(ScheduleChange)
        .where(ScheduleChange.project_id == project_id)
        .order_by(ScheduleChange.requested_at.desc())
        .limit(HISTORY_LIMIT)
    )
    return {"current": await _current(session, project_id), "history": list(history), "changes": list(changes)}


def _writer(user: User = Depends(current_active_user)) -> User:
    if user.is_demo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Demo account is read-only")
    return user


async def _cancel_pending(session: AsyncSession, project_id: uuid.UUID) -> None:
    await session.execute(
        update(ScheduleChange)
        .where(ScheduleChange.project_id == project_id, ScheduleChange.status == "pending")
        .values(status="cancelled", done_at=datetime.now(UTC))
    )


@router.post(
    "/projects/{project_id}/schedule/changes",
    response_model=ScheduleChangeRead,
    status_code=status.HTTP_201_CREATED,
)
async def request_change(
    project_id: uuid.UUID,
    data: ScheduleChangeCreate,
    user: User = Depends(_writer),
    session: AsyncSession = Depends(get_async_session),
) -> ScheduleChange:
    await _project(session, project_id, user)
    current = await _current(session, project_id)
    if current is None:
        raise HTTPException(status_code=409, detail="No schedule has been synced for this project")
    days, times = sorted(set(data.days)), sorted(set(data.times))
    if current.get("gate") and not set(days) <= set(current["gate"]):
        raise HTTPException(status_code=422, detail="The publishing script does not allow one of those days")
    if current.get("earliest") and times[0] < current["earliest"]:
        raise HTTPException(status_code=422, detail=f"The publishing script skips runs before {current['earliest']}")
    await _cancel_pending(session, project_id)
    change = ScheduleChange(project_id=project_id, days=days, times=times, requested_by=user.email)
    session.add(change)
    await session.commit()
    await session.refresh(change)
    return change


@router.delete("/projects/{project_id}/schedule/changes", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_change(
    project_id: uuid.UUID,
    user: User = Depends(_writer),
    session: AsyncSession = Depends(get_async_session),
) -> None:
    await _project(session, project_id, user)
    await _cancel_pending(session, project_id)
    await session.commit()


@agent_router.get("/sync/schedule-changes", response_model=list[AgentChange])
async def pending_changes(session: AsyncSession = Depends(get_async_session)) -> list[dict]:
    rows = await session.execute(
        select(ScheduleChange, Project.slug)
        .join(Project, Project.id == ScheduleChange.project_id)
        .where(ScheduleChange.status == "pending", Project.is_demo.is_(False))
        .order_by(ScheduleChange.requested_at)
    )
    return [{"id": c.id, "slug": slug, "days": c.days, "times": c.times} for c, slug in rows]


@agent_router.post("/sync/schedule-changes/{change_id}/result", status_code=status.HTTP_204_NO_CONTENT)
async def change_result(
    change_id: uuid.UUID, data: AgentResult, session: AsyncSession = Depends(get_async_session)
) -> None:
    change = await session.get(ScheduleChange, change_id)
    if change is None or change.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No pending change with that id")
    change.status, change.error, change.done_at = data.status, data.error, datetime.now(UTC)
    await session.commit()
