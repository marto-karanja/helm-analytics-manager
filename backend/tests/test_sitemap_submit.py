import uuid
from datetime import datetime, timedelta, timezone

import pytest_asyncio
from sqlalchemy import delete, select

from app.core import mcp_tokens
from app.db.session import async_session_maker
from app.indexing import manual
from app.indexing.submit import run_sitemap_submit_requests
from app.models.indexing import McpCall, McpToken, SitemapStatus, SitemapSubmitRequest
from app.models.project import Project
from tests.fakes import FakeResponse, FakeSession

SITEMAP = "https://ss.example/sitemap_index.xml"
OTHER = "https://ss.example/post-sitemap.xml"


@pytest_asyncio.fixture(autouse=True)
async def cleanup():
    yield
    async with async_session_maker() as db:
        await db.execute(delete(Project).where(Project.slug.like("ss-%")))
        await db.execute(delete(McpToken).where(McpToken.label.like("ss-%")))
        await db.commit()


async def make_project(gsc="https://ss.example/", paths=(SITEMAP, OTHER)) -> Project:
    async with async_session_maker() as db:
        p = Project(slug=f"ss-{uuid.uuid4().hex[:8]}", name="ss", category="seo-content-site", url="https://ss.example/", is_pipeline=True, gsc_site_url=gsc)
        db.add(p)
        await db.flush()
        for path in paths:
            db.add(SitemapStatus(project_id=p.id, path=path))
        await db.commit()
        return p


async def token(label="ss-t", scope="read", slugs=None) -> str:
    async with async_session_maker() as db:
        _, raw = await mcp_tokens.create_token(db, label, scope, slugs)
    return raw


def bearer(raw):
    return {"authorization": f"Bearer {raw}"}


def url(p):
    return f"/api/v1/projects/{p.slug}/sitemaps/submit"


async def test_read_token_is_refused(client):
    p = await make_project()
    assert (await client.post(url(p), headers=bearer(await token(scope="read")))).status_code == 403


async def test_out_of_scope_project_is_404_like_a_missing_one(client):
    mine, other = await make_project(), await make_project()
    raw = await token("ss-scoped", "write", [mine.slug])
    assert (await client.post(url(other), headers=bearer(raw))).status_code == 404
    assert (await client.post("/api/v1/projects/ss-nope/sitemaps/submit", headers=bearer(raw))).status_code == 404


async def test_default_is_the_index_and_returns_202_and_audits(client):
    p = await make_project()
    raw = await token("ss-w", "write")
    r = await client.post(url(p), headers=bearer(raw))
    assert r.status_code == 202
    body = r.json()
    assert body["queued"] is True and body["path"] == SITEMAP and "note" in body and body["id"]
    async with async_session_maker() as db:
        calls = (await db.execute(select(McpCall).where(McpCall.token_label == "ss-w", McpCall.tool == "rest:submit_sitemap"))).scalars().all()
    assert len(calls) == 1 and calls[0].status == "ok"


async def test_explicit_path_must_be_listed(client):
    p = await make_project()
    raw = await token("ss-w", "write")
    bad = await client.post(url(p), json={"path": "https://evil.example/sitemap.xml"}, headers=bearer(raw))
    assert bad.status_code == 400 and "not one of this project's sitemaps" in bad.json()["detail"]
    ok = await client.post(url(p), json={"path": OTHER}, headers=bearer(raw))
    assert ok.status_code == 202 and ok.json()["path"] == OTHER


async def test_pending_is_409_and_recent_submit_is_429():
    p = await make_project()
    async with async_session_maker() as db:
        await manual.queue_sitemap_submit(db, p, None, "t")
    async with async_session_maker() as db:
        try:
            await manual.queue_sitemap_submit(db, p, None, "t")
            raise AssertionError("expected 409")
        except manual.QueueError as exc:
            assert exc.status_code == 409
    async with async_session_maker() as db:
        req = (await db.execute(select(SitemapSubmitRequest).where(SitemapSubmitRequest.project_id == p.id))).scalar_one()
        req.done_at, req.status = datetime.now(timezone.utc), "submitted"
        await db.commit()
    async with async_session_maker() as db:
        try:
            await manual.queue_sitemap_submit(db, p, None, "t")
            raise AssertionError("expected 429")
        except manual.QueueError as exc:
            assert exc.status_code == 429
    # 25 hours later it is allowed again
    async with async_session_maker() as db:
        out = await manual.queue_sitemap_submit(db, p, None, "t", now=datetime.now(timezone.utc) + timedelta(hours=25))
    assert out["queued"] is True


async def test_a_failed_submit_does_not_block_a_retry():
    p = await make_project()
    async with async_session_maker() as db:
        await manual.queue_sitemap_submit(db, p, None, "t")
    session = FakeSession()
    session.put_response = FakeResponse(status_code=403)
    session.put_response.text = "forbidden"
    await run_sitemap_submit_requests(async_session_maker, session)
    async with async_session_maker() as db:
        out = await manual.queue_sitemap_submit(db, p, None, "t")
    assert out["queued"] is True


async def test_no_search_console_property_is_409(client):
    p = await make_project(gsc=None)
    assert (await client.post(url(p), headers=bearer(await token("ss-w", "write")))).status_code == 409


async def test_collector_success_calls_google_and_refreshes_status():
    p = await make_project()
    async with async_session_maker() as db:
        await manual.queue_sitemap_submit(db, p, OTHER, "t")
    session = FakeSession()
    session.get_responses["https://searchconsole.googleapis.com/webmasters/v3/sites/https%3A%2F%2Fss.example%2F/sitemaps"] = FakeResponse(
        {"sitemap": [{"path": OTHER, "lastSubmitted": "2026-11-19T10:00:00.000Z"}]}
    )
    assert await run_sitemap_submit_requests(async_session_maker, session) == 1
    put = [c for c in session.calls if c.get("method") == "PUT"]
    assert len(put) == 1 and put[0]["url"].endswith("/sitemaps/https%3A%2F%2Fss.example%2Fpost-sitemap.xml")
    async with async_session_maker() as db:
        req = (await db.execute(select(SitemapSubmitRequest).where(SitemapSubmitRequest.project_id == p.id))).scalar_one()
        status = (await db.execute(select(SitemapStatus).where(SitemapStatus.project_id == p.id, SitemapStatus.path == OTHER))).scalar_one()
    assert req.status == "submitted" and req.error is None and req.done_at is not None
    assert status.last_submitted is not None and status.last_submitted.year == 2026


async def test_collector_permission_failure_is_readable(client):
    p = await make_project()
    raw = await token("ss-w", "write")
    assert (await client.post(url(p), headers=bearer(raw))).status_code == 202
    session = FakeSession()
    session.put_response = FakeResponse(status_code=403)
    session.put_response.text = "User does not have sufficient permission"
    await run_sitemap_submit_requests(async_session_maker, session)
    shown = (await client.get(f"/api/v1/projects/{p.slug}/sitemaps", headers=bearer(raw))).json()
    assert shown["last_submit"]["status"] == "failed"
    assert "Full or Owner" in shown["last_submit"]["error"]


async def test_default_sitemap_prefers_an_index_name():
    assert manual.default_sitemap([OTHER, SITEMAP]) == SITEMAP
    assert manual.default_sitemap(["https://x/b-long-sitemap.xml", "https://x/a.xml"]) == "https://x/a.xml"
    assert manual.default_sitemap([]) is None
