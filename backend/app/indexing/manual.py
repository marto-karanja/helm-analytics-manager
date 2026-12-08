"""Manual "Inspect now": validation, budget accounting and queueing, shared by the REST API and the MCP server."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_settings import effective_budget, get_setting
from app.indexing.jobs import inspections_today
from app.models.indexing import InspectRequest, RollupRequest, SitemapStatus, SitemapSubmitRequest, SitemapUrl
from app.models.project import Project


class QueueError(Exception):
    """A refusal with the HTTP status the REST API should answer with."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


async def budget_state(session: AsyncSession) -> dict[str, int]:
    budget = effective_budget(await get_setting(session, "inspection_budget"))
    spent = sum((await inspections_today(session, datetime.now(timezone.utc))).values())
    queued = (
        await session.execute(select(func.count()).select_from(InspectRequest).where(InspectRequest.done_at.is_(None)))
    ).scalar_one()
    return {"budget": budget, "spent_today": spent, "queued": queued, "remaining": max(0, budget - spent - queued)}


async def queue_inspection(session: AsyncSession, project: Project, url: str, requested_by: str) -> dict:
    """Queues one inspection for the collector, which holds the Google credentials. Raises QueueError."""
    if not project.gsc_site_url:
        raise QueueError(409, "This project has no Search Console property")
    known = (
        await session.execute(
            select(SitemapUrl.id).where(SitemapUrl.project_id == project.id, SitemapUrl.url == url, SitemapUrl.removed_at.is_(None))
        )
    ).first()
    if known is None:
        raise QueueError(404, "That URL is not in the project's sitemap")
    already = (
        await session.execute(
            select(InspectRequest.id).where(
                InspectRequest.project_id == project.id, InspectRequest.url == url, InspectRequest.done_at.is_(None)
            )
        )
    ).first()
    if already is not None:
        raise QueueError(409, "An inspection for this URL is already queued")
    state = await budget_state(session)
    if state["remaining"] <= 0:
        raise QueueError(429, "Today's inspection budget is used up")
    request = InspectRequest(project_id=project.id, url=url, requested_by=requested_by)
    session.add(request)
    await session.commit()
    return {"queued": True, "id": request.id, "budget": {**state, "remaining": state["remaining"] - 1}}


SUBMIT_HOURS_BETWEEN = 24
PREFERRED_SITEMAP_NAMES = ("sitemap_index.xml", "sitemap.xml")


def default_sitemap(paths: list[str]) -> str | None:
    """The project's main sitemap index: a conventional index name if listed, else the shortest listed URL."""
    for name in PREFERRED_SITEMAP_NAMES:
        for p in sorted(paths):
            if p.rstrip("/").endswith("/" + name):
                return p
    return min(paths, key=lambda p: (len(p), p)) if paths else None


async def queue_sitemap_submit(
    session: AsyncSession, project: Project, path: str | None, requested_by: str, now: datetime | None = None
) -> dict:
    """Queues a sitemaps.submit for the collector (it alone holds the read/write Search Console scope).
    Refusals: 409 no Search Console property or a request already pending, 400 a path Search Console does not list
    for this project, 429 a successful or pending submit within the last 24 hours. A failed submit does not count,
    so the owner can retry straight after fixing the property permission."""
    now = now or datetime.now(timezone.utc)
    if not project.gsc_site_url:
        raise QueueError(409, "This project has no Search Console property")
    listed = [s for (s,) in (await session.execute(select(SitemapStatus.path).where(SitemapStatus.project_id == project.id))).all()]
    if path is None:
        path = default_sitemap(listed)
        if path is None:
            raise QueueError(400, "No sitemap is listed for this project yet (GET /sitemaps is empty); wait for the daily sitemap walk or pass a path.")
    elif path not in listed:
        raise QueueError(400, f"{path!r} is not one of this project's sitemaps. Use one of: {', '.join(sorted(listed)) or '(none listed yet)'}")
    pending = (
        await session.execute(select(SitemapSubmitRequest.id).where(SitemapSubmitRequest.project_id == project.id, SitemapSubmitRequest.done_at.is_(None)))
    ).first()
    if pending is not None:
        raise QueueError(409, "A sitemap submit for this project is already queued")
    last = (
        await session.execute(
            select(func.max(SitemapSubmitRequest.requested_at)).where(
                SitemapSubmitRequest.project_id == project.id, SitemapSubmitRequest.status != "failed"
            )
        )
    ).scalar_one()
    if last is not None and now - last < timedelta(hours=SUBMIT_HOURS_BETWEEN):
        wait = SUBMIT_HOURS_BETWEEN - int((now - last).total_seconds() // 3600)
        raise QueueError(429, f"A sitemap was submitted for this project within the last {SUBMIT_HOURS_BETWEEN} hours; try again in about {wait} hours")
    request = SitemapSubmitRequest(project_id=project.id, path=path, requested_by=requested_by)
    session.add(request)
    await session.commit()
    return {
        "queued": True,
        "id": request.id,
        "path": path,
        "note": "The collector submits queued sitemaps within about a minute. GET /sitemaps then shows an updated last_submitted; if Google refuses, `last_submit` there shows status failed with the reason.",
    }


MIN_MINUTES_BETWEEN_REFRESHES = 30


async def queue_rollup(session: AsyncSession, project: Project, requested_by: str, now: datetime | None = None) -> dict:
    """Queues an on-demand ranking refresh for the collector. One pending request per project, and at most one
    refresh per project every 30 minutes, so a loop in a script cannot hammer the Search Console API."""
    now = now or datetime.now(timezone.utc)
    if not project.gsc_site_url:
        raise QueueError(409, "This project has no Search Console property")
    pending = (
        await session.execute(select(RollupRequest.id).where(RollupRequest.project_id == project.id, RollupRequest.done_at.is_(None)))
    ).first()
    if pending is not None:
        raise QueueError(409, "A refresh for this project is already queued")
    last = (await session.execute(select(func.max(RollupRequest.requested_at)).where(RollupRequest.project_id == project.id))).scalar_one()
    if last is not None and now - last < timedelta(minutes=MIN_MINUTES_BETWEEN_REFRESHES):
        wait = MIN_MINUTES_BETWEEN_REFRESHES - int((now - last).total_seconds() // 60)
        raise QueueError(429, f"A refresh was requested recently; try again in about {wait} minutes")
    request = RollupRequest(project_id=project.id, requested_by=requested_by)
    session.add(request)
    await session.commit()
    return {"queued": True, "id": request.id, "note": "The collector runs queued refreshes within about a minute; poll the rankings for last_refreshed_at."}
