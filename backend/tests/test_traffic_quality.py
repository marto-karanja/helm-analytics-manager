"""GA4 channels/quality, the sessions_low_quality alert, Discover/News surfaces, and the impressions-collapse rule,
using the futboltrivia audit scenario (2026-11-19): ~3,700 sessions in 28 days, 0 clicks, impressions 30-150 a day
until 2026-10-17 and nothing after 2026-10-19."""
import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete

from app import traffic_quality as tq
from app.collector import alerts as alert_rules
from app.collector.ga4_breakdown import fetch_ga4_breakdown, fetch_surface_daily
from app.collector.summary import compute_summary, impressions_drop
from app.core import mcp_tokens
from app.db.session import async_session_maker
from app.models.indexing import Ga4Breakdown, McpToken, TrafficSurfaceDaily
from app.models.project import Project
from tests.fakes import FakeResponse, FakeSession

TODAY = date(2026, 11, 19)


@pytest_asyncio.fixture(autouse=True)
async def cleanup():
    yield
    async with async_session_maker() as db:
        await db.execute(delete(Project).where(Project.slug.like("tq-%")))
        await db.execute(delete(McpToken).where(McpToken.label.like("tq-%")))
        await db.commit()


def bearer(raw):
    return {"authorization": f"Bearer {raw}"}


async def token(label="tq-t", scope="read", slugs=None) -> str:
    async with async_session_maker() as db:
        _, raw = await mcp_tokens.create_token(db, label, scope, slugs)
    return raw


async def make_project(ga4="properties/1", gsc="https://tq.example/") -> Project:
    async with async_session_maker() as db:
        p = Project(slug=f"tq-{uuid.uuid4().hex[:8]}", name="tq", category="seo-content-site", url="https://tq.example/", is_pipeline=True, ga4_property_id=ga4, gsc_site_url=gsc)
        db.add(p)
        await db.commit()
        return p


def bot_rows(days=28, per_day_direct=120, per_day_search=12):
    """futboltrivia-like: mostly Direct, browser-like, nobody stays; a little healthy organic search."""
    channel, country = [], []
    for i in range(days):
        d = TODAY - timedelta(days=i)
        channel.append({"metric_date": d, "key": "Direct", "channel": "Direct", "sessions": per_day_direct, "engaged_sessions": 5, "duration_seconds": per_day_direct * 2.0})
        channel.append({"metric_date": d, "key": "Organic Search", "channel": "Organic Search", "sessions": per_day_search, "engaged_sessions": 9, "duration_seconds": per_day_search * 60.0})
        country.append({"metric_date": d, "key": "United States", "channel": "Direct", "sessions": per_day_direct, "engaged_sessions": 5, "duration_seconds": per_day_direct * 2.0})
        country.append({"metric_date": d, "key": "Kenya", "channel": "Organic Search", "sessions": per_day_search, "engaged_sessions": 9, "duration_seconds": per_day_search * 60.0})
    return channel, country


async def store(p, kind, rows):
    async with async_session_maker() as db:
        for r in rows:
            db.add(Ga4Breakdown(project_id=p.id, kind=kind, metric_date=r["metric_date"], key=r["key"], channel=r["channel"], sessions=r["sessions"], engaged_sessions=r["engaged_sessions"], duration_seconds=r["duration_seconds"]))
        await db.commit()


# ---------------------------------------------------------------- the heuristic and the alert


def test_futboltrivia_scenario_fires_sessions_low_quality():
    channel, country = bot_rows(days=14)
    summary = tq.quality_summary(channel, country, 14)
    assert summary["sessions"] > 1800 and summary["sessions_per_day"] >= 130
    assert summary["suspected_bot_share"] > 0.85 and summary["direct_share"] > 0.9
    alert = alert_rules.evaluate({"clicks": None, "impressions": None, "sessions": {"recent": 900, "prior": 900, "pct_change": 0}, "position": {}}, True, summary)
    (low,) = [a for a in alert if a["kind"] == "sessions_low_quality"]
    assert low["severity"] == "yellow" and "Heuristic" in low["message"]


def test_healthy_traffic_does_not_fire():
    channel = [{"metric_date": TODAY, "key": "Organic Search", "channel": "Organic Search", "sessions": 1000, "engaged_sessions": 700, "duration_seconds": 60000.0}]
    summary = tq.quality_summary(channel, [{"metric_date": TODAY, "key": "Kenya", "channel": "Organic Search", "sessions": 1000, "engaged_sessions": 700, "duration_seconds": 60000.0}], 14)
    assert tq.evaluate_quality(summary) is None


def test_low_volume_never_fires_even_if_all_of_it_looks_bad():
    channel = [{"metric_date": TODAY, "key": "Direct", "channel": "Direct", "sessions": 200, "engaged_sessions": 0, "duration_seconds": 0.0}]  # 200 / 14 = 14 a day
    summary = tq.quality_summary(channel, [{"metric_date": TODAY, "key": "US", "channel": "Direct", "sessions": 200, "engaged_sessions": 0, "duration_seconds": 0.0}], 14)
    assert summary["suspected_bot_share"] == 1.0 and tq.evaluate_quality(summary) is None


def test_direct_dominance_alone_can_fire_with_low_engagement():
    # Country rows are mixed (not flagged), but Direct is 80% of sessions at 10% engagement.
    channel = [
        {"metric_date": TODAY, "key": "Direct", "channel": "Direct", "sessions": 1600, "engaged_sessions": 160, "duration_seconds": 1600 * 30.0},
        {"metric_date": TODAY, "key": "Organic Search", "channel": "Organic Search", "sessions": 400, "engaged_sessions": 300, "duration_seconds": 400 * 60.0},
    ]
    country = [{"metric_date": TODAY, "key": "US", "channel": "Direct", "sessions": 2000, "engaged_sessions": 460, "duration_seconds": 2000 * 40.0}]
    summary = tq.quality_summary(channel, country, 14)
    assert summary["suspected_bot_share"] == 0.0
    assert tq.evaluate_quality(summary)["kind"] == "sessions_low_quality"


def test_tiny_rows_are_not_classified():
    assert tq.is_low_quality(tq.MIN_ROW_SESSIONS - 1, 0, 0.0) is False
    assert tq.is_low_quality(tq.MIN_ROW_SESSIONS, 0, 0.0) is True
    assert tq.is_low_quality(100, 40, 100.0) is False


# ---------------------------------------------------------------- endpoints


async def test_channels_and_quality_endpoints_return_data(client):
    p = await make_project()
    channel, country = bot_rows()
    await store(p, "channel", channel)
    await store(p, "country_channel", country)
    await store(p, "landing_channel", [{**r, "key": "/post-1"} for r in country])
    await store(p, "source_medium", [{**r, "key": "(direct) / (none)", "channel": ""} for r in channel if r["key"] == "Direct"])
    raw = await token()
    ch = (await client.get(f"/api/v1/projects/{p.slug}/traffic/channels?days=28", headers=bearer(raw))).json()
    assert ch["total_sessions"] == 28 * 132 and ch["channels"][0]["channel"] == "Direct"
    assert abs(ch["channels"][0]["share"] - 120 / 132) < 0.001 and ch["range"]["days"] == 28
    assert ch["source_medium"][0]["source_medium"] == "(direct) / (none)" and len(ch["daily_by_channel"]["Direct"]) == 28
    q = (await client.get(f"/api/v1/projects/{p.slug}/traffic/quality", headers=bearer(raw))).json()
    assert q["suspected_bot_share"] > 0.85 and q["heuristic"]["engagement_rate_below"] == tq.LOW_ENGAGEMENT_RATE
    assert q["countries"][0]["country"] == "United States" and q["countries"][0]["top_channel"] == "Direct" and q["countries"][0]["low_quality"] is True
    assert q["landing_pages"][0]["landing_page"] == "/post-1"
    assert q["top_low_engagement_combinations"][0]["country"] == "United States"


async def test_no_channel_data_is_an_error_not_an_empty_200(client):
    p = await make_project()
    r = await client.get(f"/api/v1/projects/{p.slug}/traffic/channels", headers=bearer(await token()))
    assert r.status_code == 400 and "No GA4 channel data" in r.json()["detail"]
    nga = await make_project(ga4=None)
    r = await client.get(f"/api/v1/projects/{nga.slug}/traffic/quality", headers=bearer(await token()))
    assert r.status_code == 400 and "no GA4 property" in r.json()["detail"]


async def test_channel_endpoints_respect_token_scope_and_days(client):
    mine, other = await make_project(), await make_project()
    raw = await token("tq-scoped", "read", [mine.slug])
    assert (await client.get(f"/api/v1/projects/{other.slug}/traffic/channels", headers=bearer(raw))).status_code == 404
    assert (await client.get(f"/api/v1/projects/{mine.slug}/traffic/channels?days=0", headers=bearer(raw))).status_code == 422
    assert (await client.get(f"/api/v1/projects/{mine.slug}/traffic/channels?days=366", headers=bearer(raw))).status_code == 422


async def test_surface_without_data_is_an_explicit_empty_result(client):
    p = await make_project()
    raw = await token()
    out = (await client.get(f"/api/v1/projects/{p.slug}/traffic?surface=discover", headers=bearer(raw))).json()
    assert out["surface"] == "discover" and out["totals"] is None and out["daily"] == [] and "no Discover data" in out["note"]
    assert (await client.get(f"/api/v1/projects/{p.slug}/traffic?surface=bogus", headers=bearer(raw))).status_code == 422


async def test_surface_with_data_and_web_default(client):
    p = await make_project()
    async with async_session_maker() as db:
        for i in range(3):
            db.add(TrafficSurfaceDaily(project_id=p.id, surface="discover", metric_date=TODAY - timedelta(days=i), clicks=i, impressions=100 + i, ctr=0.01, avg_position=2.0))
        await db.commit()
    raw = await token()
    out = (await client.get(f"/api/v1/projects/{p.slug}/traffic?surface=discover&days=2", headers=bearer(raw))).json()
    assert out["days"] == 2 and out["totals"]["impressions"] == 100 + 101
    web = (await client.get(f"/api/v1/projects/{p.slug}/traffic", headers=bearer(raw))).json()
    assert web.get("surface", "web") == "web"
    news = (await client.get(f"/api/v1/projects/{p.slug}/traffic?surface=news", headers=bearer(raw))).json()
    assert news["totals"] is None and "Google News" in news["note"]


async def test_surface_with_only_zero_days_says_so(client):
    # The live shape: one zero row per day, no position.
    p = await make_project()
    async with async_session_maker() as db:
        for i in range(3):
            db.add(TrafficSurfaceDaily(project_id=p.id, surface="discover", metric_date=TODAY - timedelta(days=i), clicks=0, impressions=0, ctr=0.0, avg_position=None))
        await db.commit()
    raw = await token()
    out = (await client.get(f"/api/v1/projects/{p.slug}/traffic?surface=discover", headers=bearer(raw))).json()
    assert out["totals"] == {"clicks": 0, "impressions": 0} and out["daily"] == [] and out["days"] == 3
    assert "No Discover impressions" in out["note"]


# ---------------------------------------------------------------- collector fetchers


def test_ga4_breakdown_parses_rows_and_weights_duration():
    def respond(url, body):
        assert [d["name"] for d in body["dimensions"]] == ["date", "country", "sessionDefaultChannelGroup"]
        return FakeResponse({"rows": [{"dimensionValues": [{"value": "20261118"}, {"value": "Kenya"}, {"value": "Direct"}], "metricValues": [{"value": "10"}, {"value": "2"}, {"value": "3.5"}]}]})

    (row,) = fetch_ga4_breakdown(FakeSession(respond), "properties/9", date(2026, 11, 1), date(2026, 11, 19), "country_channel")
    assert row == {"kind": "country_channel", "metric_date": date(2026, 11, 18), "key": "Kenya", "channel": "Direct", "sessions": 10, "engaged_sessions": 2, "duration_seconds": 35.0}


def test_surface_pull_uses_the_documented_type_values():
    seen = []

    def respond(url, body):
        seen.append(body["type"])
        return FakeResponse({"rows": [{"keys": ["2026-11-10"], "clicks": 3, "impressions": 90, "ctr": 0.03, "position": 4.2}]})

    session = FakeSession(respond)
    assert fetch_surface_daily(session, "https://tq.example/", date(2026, 11, 1), date(2026, 11, 16), "discover")[0]["impressions"] == 90
    fetch_surface_daily(session, "https://tq.example/", date(2026, 11, 1), date(2026, 11, 16), "news")
    assert seen == ["discover", "googleNews"]  # `news` here means news.google.com / the Google News app


@pytest.mark.parametrize("surface", ["discover", "news"])
def test_surface_rows_without_position_are_kept(surface):
    # The live shape: Discover and Google News rows have no "position" key.
    session = FakeSession(lambda url, body: FakeResponse({"rows": [{"keys": ["2026-11-10"], "clicks": 3, "impressions": 90, "ctr": 0.03}]}))
    (row,) = fetch_surface_daily(session, "https://tq.example/", date(2026, 11, 1), date(2026, 11, 16), surface)
    assert (row["clicks"], row["impressions"], row["avg_position"]) == (3, 90, None)


# ---------------------------------------------------------------- impressions collapse (the C5 scenario)


def futboltrivia_rows(zero_rows=True):
    rows = []
    d = date(2026, 9, 1)
    while d <= date(2026, 10, 17):
        rows.append({"metric_date": d, "impressions": 30 + (d.toordinal() * 37) % 121, "clicks": 0, "avg_position": 12.0, "sessions": 80})
        d += timedelta(days=1)
    rows += [{"metric_date": date(2026, 10, 18), "impressions": 2, "clicks": 0, "avg_position": 30.0, "sessions": 80}, {"metric_date": date(2026, 10, 19), "impressions": 1, "clicks": 0, "avg_position": 30.0, "sessions": 80}]
    if zero_rows:
        d = date(2026, 10, 20)
        while d <= date(2026, 11, 16):
            rows.append({"metric_date": d, "impressions": 0, "clicks": 0, "avg_position": None, "sessions": 80})
            d += timedelta(days=1)
    return rows


def kinds(rows, today):
    return [a["kind"] for a in alert_rules.evaluate(compute_summary(rows, today))]


def test_sustained_collapse_trips_and_keeps_tripping_for_weeks():
    rows = futboltrivia_rows()
    # 7 consecutive days under 5% of baseline: first true on 2026-10-29's window (the old rule also fired here) ...
    assert "zero_impressions" in kinds(rows, date(2026, 10, 30))
    # ... and, unlike the old prior-week comparison, it still fires once both weeks are zero, e.g. on audit day.
    assert "zero_impressions" in kinds(rows, TODAY)
    assert "zero_impressions" in kinds(rows, date(2026, 11, 6))


def test_stray_impressions_do_not_hide_a_collapse_and_omitted_days_count_as_zero():
    rows = futboltrivia_rows(zero_rows=False)  # Search Console omits zero days
    assert "zero_impressions" in kinds(rows, TODAY)
    stray = rows + [{"metric_date": date(2026, 11, 10), "impressions": 4, "clicks": 0, "avg_position": 20.0, "sessions": 1}]
    assert "zero_impressions" in kinds(stray, TODAY)  # 4 stray impressions: far below 5% of ~90 a day


def test_recovery_clears_it_and_a_short_dip_does_not_trip_it():
    recovered = futboltrivia_rows() + [{"metric_date": date(2026, 11, d), "impressions": 60, "clicks": 1, "avg_position": 9.0, "sessions": 80} for d in range(10, 17)]
    assert "zero_impressions" not in kinds(recovered, TODAY)
    dip = [r for r in futboltrivia_rows() if r["metric_date"] <= date(2026, 10, 17)]
    assert "zero_impressions" not in kinds(dip, date(2026, 10, 20))  # only 0-3 days of the 7 are in the dip yet


def test_tiny_sites_and_projects_without_search_data_are_left_alone():
    small = [{"metric_date": TODAY - timedelta(days=30 + i), "impressions": 4 if i % 2 else 5, "clicks": 0, "avg_position": 20.0, "sessions": None} for i in range(40)]
    assert impressions_drop(small, TODAY)["baseline_daily"] < alert_rules.IMPRESSIONS_MIN_BASELINE_DAILY
    assert "zero_impressions" not in kinds(small, TODAY)
    assert impressions_drop([{"metric_date": TODAY, "impressions": None, "clicks": None, "avg_position": None, "sessions": 5}], TODAY) is None


# ---------------------------------------------------------------- web UI route


async def test_ui_sources_route_returns_channels_and_countries(auth_client):
    p = await make_project()
    channel, country = bot_rows()
    await store(p, "channel", channel)
    await store(p, "country_channel", country)
    out = (await auth_client.get(f"/api/projects/{p.id}/traffic/sources?days=90")).json()
    assert out["available"] is True and out["total_sessions"] == 28 * 132
    assert out["channels"][0]["channel"] == "Direct" and out["countries"][0]["country"] == "United States"
    assert out["data_from"] > out["range"]["start"] and out["range"]["days"] == 90


async def test_ui_sources_route_empty_auth_and_unknown(client, auth_client):
    p = await make_project()
    out = (await auth_client.get(f"/api/projects/{p.id}/traffic/sources")).json()
    assert out["available"] is False and "No GA4 channel data" in out["note"]
    assert (await auth_client.get(f"/api/projects/{uuid.uuid4()}/traffic/sources")).status_code == 404
    del client.headers["Authorization"]
    assert (await client.get(f"/api/projects/{p.id}/traffic/sources")).status_code == 401
