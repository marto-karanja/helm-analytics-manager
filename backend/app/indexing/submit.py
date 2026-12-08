"""Collector side of "submit sitemap": runs queued SitemapSubmitRequests against Search Console's sitemaps.submit
and records the outcome, readable by the caller through GET /sitemaps (`last_submit`).

Google has no API to request indexing of a URL (URL Inspection is read-only; the Indexing API officially covers only
job-posting and livestream pages), so a sitemap submit is the only way Helm can nudge Google toward new URLs."""
import asyncio
import logging
import urllib.parse
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import select

from app.indexing.jobs import _store_sitemap_status
from app.models.indexing import SitemapSubmitRequest
from app.models.project import Project

logger = logging.getLogger("helm.indexing")

SUBMIT_URL = "https://searchconsole.googleapis.com/webmasters/v3/sites/{site}/sitemaps/{feedpath}"


class SubmitError(Exception):
    """A failure whose message is shown to the caller verbatim."""


def explain_failure(status_code: int, body: str) -> str:
    if status_code == 403:
        return (
            "Search Console refused the submit (403): the Google account Helm uses is probably only a Restricted user on "
            "this property, or lacks the read/write scope. It needs Full or Owner permission on the property."
        )
    if status_code == 404:
        return "Search Console does not know this property or sitemap (404): check the property is verified for the Helm account."
    if status_code == 429:
        return "Search Console rate-limited the submit (429); it will not be retried automatically."
    return f"Search Console answered HTTP {status_code}: {body[:200]}"


def submit_sitemap(google_session, site_url: str, path: str) -> None:
    url = SUBMIT_URL.format(site=urllib.parse.quote(site_url, safe=""), feedpath=urllib.parse.quote(path, safe=""))
    response = google_session.put(url, timeout=60)
    if response.status_code >= 400:
        raise SubmitError(explain_failure(response.status_code, response.text))


async def run_sitemap_submit_requests(session_factory: Callable, google_session, now: datetime | None = None) -> int:
    """Processes queued submits. Each ends as `submitted` or `failed` (with the reason), never silently."""
    async with session_factory() as db:
        pending = list(
            (
                await db.execute(
                    select(SitemapSubmitRequest).where(SitemapSubmitRequest.done_at.is_(None)).order_by(SitemapSubmitRequest.requested_at).limit(50)
                )
            ).scalars()
        )
    for request in pending:
        status, error = "submitted", None
        async with session_factory() as db:
            project = await db.get(Project, request.project_id)
            try:
                if project is None or not project.gsc_site_url:
                    raise SubmitError("project has no Search Console property")
                await asyncio.to_thread(submit_sitemap, google_session, project.gsc_site_url, request.path)
                try:  # refresh last_submitted for GET /sitemaps; a failed refresh does not undo the submit
                    await _store_sitemap_status(db, project, google_session)
                except Exception:  # noqa: BLE001
                    await db.rollback()
                    logger.warning("sitemap submitted for %s but the status refresh failed", project.slug)
            except SubmitError as exc:
                status, error = "failed", str(exc)
            except Exception as exc:  # noqa: BLE001 -- network errors and the like, recorded on the request
                logger.exception("sitemap submit failed for project %s", request.project_id)
                status, error = "failed", f"{type(exc).__name__}: {exc}"[:300]
            row = await db.get(SitemapSubmitRequest, request.id)
            row.status, row.error, row.done_at = status, error, now or datetime.now(timezone.utc)
            await db.commit()
    return len(pending)
