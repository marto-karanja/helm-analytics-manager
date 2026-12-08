import uuid
from datetime import date

import pytest_asyncio
from sqlalchemy import delete

from app.core import mcp_tokens
from app.db.session import async_session_maker
from app.indexing import rankings
from app.mcp_server import server
from app.models.indexing import GscQueryRollup, McpToken
from app.models.project import Project


@pytest_asyncio.fixture(autouse=True)
async def cleanup():
    yield
    async with async_session_maker() as db:
        await db.execute(delete(Project).where(Project.slug.like("vr-%")))
        await db.execute(delete(McpToken).where(McpToken.label.like("vr-%")))
        await db.commit()


async def make_project() -> Project:
    async with async_session_maker() as db:
        p = Project(slug=f"vr-{uuid.uuid4().hex[:8]}", name="vr", category="seo-content-site", url="https://vr.example/", is_pipeline=True, gsc_site_url="https://vr.example/")
        db.add(p)
        await db.commit()
        return p


async def token(label="vr-t", scope="read", slugs=None) -> str:
    async with async_session_maker() as db:
        _, raw = await mcp_tokens.create_token(db, label, scope, slugs)
    return raw


def bearer(raw):
    return {"authorization": f"Bearer {raw}"}


# ---------------------------------------------------------------- dated reports under /api/v1


async def test_dated_reports_are_available_to_a_scoped_read_token(client):
    mine, other = await make_project(), await make_project()
    raw = await token("vr-scoped", "read", [mine.slug])
    for name in ("indexing", "non-indexed", "traffic"):
        r = await client.get(f"/api/v1/projects/{mine.slug}/reports/{name}?as_of=2026-10-18", headers=bearer(raw))
        assert r.status_code == 200, (name, r.text)
        body = r.json()
        assert body["name"] == name and "basis" in body["meta"]
    assert (await client.get(f"/api/v1/projects/{other.slug}/reports/indexing", headers=bearer(raw))).status_code == 404
    assert (await client.get(f"/api/v1/projects/{mine.slug}/reports/indexing")).status_code == 401


async def test_report_errors_are_clear(client):
    p = await make_project()
    raw = await token()
    assert (await client.get(f"/api/v1/projects/{p.slug}/reports/nope", headers=bearer(raw))).status_code == 400
    assert (await client.get(f"/api/v1/projects/{p.slug}/reports/indexing?as_of=2999-01-01", headers=bearer(raw))).status_code == 400
    assert (await client.get(f"/api/v1/projects/{p.slug}/reports/indexing?as_of=yesterday", headers=bearer(raw))).status_code == 400


async def test_compare_and_catalog(client):
    p = await make_project()
    raw = await token()
    r = await client.get(f"/api/v1/projects/{p.slug}/reports/indexing/compare?a=2026-10-10&b=2026-10-20", headers=bearer(raw))
    assert r.status_code == 200 and "columns" in r.json() and "change_column" in r.json()["meta"]
    catalog = (await client.get("/api/v1/reports", headers=bearer(raw))).json()
    assert {"indexing", "non-indexed", "rankings"} <= {x["name"] for x in catalog["reports"]}


async def test_mcp_exposes_the_new_tools():
    names = {t.name for t in await server.mcp.list_tools()}
    assert {"get_report", "compare_report", "list_reports", "get_traffic_channels", "get_traffic_quality", "submit_sitemap", "get_traffic"} <= names


# ---------------------------------------------------------------- rankings freshness (the 2026-11-19 audit)


async def test_old_latest_week_means_no_impressions_not_stale_data():
    p = await make_project()
    async with async_session_maker() as db:
        db.add(GscQueryRollup(project_id=p.id, week_start=date(2026, 10, 12), query="q", page="https://vr.example/a", clicks=0, impressions=120, position_avg=11.0))
        await db.commit()
    async with async_session_maker() as db:
        stale = await rankings.page_rankings(db, p, weeks=1, min_impressions=0, as_of=date(2026, 11, 19))
        fresh = await rankings.page_rankings(db, p, weeks=1, min_impressions=0, as_of=date(2026, 10, 25))
    assert stale["window"]["latest_week_start"] == date(2026, 10, 12)
    assert stale["data_through"] == date(2026, 10, 18) and stale["window_has_recent_data"] is False
    assert "no impressions" in stale["freshness_note"] and "last_refreshed_at" in stale["freshness_note"]
    assert fresh["window_has_recent_data"] is True and "freshness_note" not in fresh
