"""GA4 Data API pulls for channel and quality reporting, and Search Console Discover / Google News totals.

Run by the collector (the only service holding Google credentials); the web container reads what is stored here."""
import asyncio
import urllib.parse
import uuid
from datetime import date, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.collector.summary import GSC_LAG_DAYS
from app.models.indexing import Ga4Breakdown, TrafficSurfaceDaily

REQUEST_TIMEOUT_SECONDS = 60
GA4_URL = "https://analyticsdata.googleapis.com/v1beta/{property_id}:runReport"
GSC_URL = "https://searchconsole.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"
PAGE_LIMIT = 10000
MAX_PAGES = 5  # 50k rows per breakdown per pull; these sites are far smaller
UPSERT_CHUNK = 2000

# kind -> (GA4 dimensions besides date, which of them is the row key, which is the channel group)
BREAKDOWNS: dict[str, tuple[tuple[str, ...], int, int | None]] = {
    "channel": (("sessionDefaultChannelGroup",), 0, 0),
    "source_medium": (("sessionSourceMedium",), 0, None),
    "country_channel": (("country", "sessionDefaultChannelGroup"), 0, 1),
    "landing_channel": (("landingPage", "sessionDefaultChannelGroup"), 0, 1),
}
METRICS = ("sessions", "engagedSessions", "averageSessionDuration")

# Our name -> Search Console searchAnalytics `type`. "news" here is news.google.com and the Google News app
# (type googleNews), not the "News" tab in Google Search (type news), which these sites do not target.
SURFACES = {"discover": "discover", "news": "googleNews"}


def _dashed(yyyymmdd: str) -> str:
    return f"{yyyymmdd[0:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def fetch_ga4_breakdown(session, property_id: str, start: date, end: date, kind: str) -> list[dict]:
    dimensions, key_at, channel_at = BREAKDOWNS[kind]
    rows: list[dict] = []
    for page in range(MAX_PAGES):
        body = {
            "dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
            "dimensions": [{"name": "date"}, *({"name": d} for d in dimensions)],
            "metrics": [{"name": m} for m in METRICS],
            "limit": PAGE_LIMIT,
            "offset": page * PAGE_LIMIT,
        }
        response = session.post(GA4_URL.format(property_id=property_id), json=body, timeout=REQUEST_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()
        batch = payload.get("rows", [])
        for row in batch:
            dims = [d["value"] for d in row["dimensionValues"]]
            sessions = int(row["metricValues"][0]["value"])
            rows.append(
                {
                    "kind": kind,
                    "metric_date": date.fromisoformat(_dashed(dims[0])),
                    "key": dims[1 + key_at],
                    "channel": dims[1 + channel_at] if channel_at is not None else "",
                    "sessions": sessions,
                    "engaged_sessions": int(row["metricValues"][1]["value"]),
                    "duration_seconds": float(row["metricValues"][2]["value"]) * sessions,
                }
            )
        if len(batch) < PAGE_LIMIT:
            break
    return rows


def fetch_all_breakdowns(session, property_id: str, start: date, end: date) -> list[dict]:
    rows: list[dict] = []
    for kind in BREAKDOWNS:
        rows.extend(fetch_ga4_breakdown(session, property_id, start, end, kind))
    return rows


async def store_breakdowns(db: AsyncSession, project_id: uuid.UUID, rows: list[dict]) -> int:
    for start in range(0, len(rows), UPSERT_CHUNK):
        chunk = rows[start : start + UPSERT_CHUNK]
        statement = insert(Ga4Breakdown).values([{**r, "project_id": project_id} for r in chunk])
        await db.execute(
            statement.on_conflict_do_update(
                constraint="uq_ga4_breakdown_row",
                set_={c: statement.excluded[c] for c in ("sessions", "engaged_sessions", "duration_seconds")},
            )
        )
    await db.commit()
    return len(rows)


def fetch_surface_daily(session, site_url: str, start: date, end: date, surface: str) -> list[dict]:
    """Daily clicks and impressions for one surface. Discover and Google News have no query data worth keeping, so
    this groups by date only; days without data are omitted by Search Console."""
    url = GSC_URL.format(site=urllib.parse.quote(site_url, safe=""))
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "dimensions": ["date"],
        "type": SURFACES[surface],
        "rowLimit": 25000,
    }
    response = session.post(url, json=body, timeout=REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return [
        {
            "surface": surface,
            "metric_date": date.fromisoformat(row["keys"][0]),
            "clicks": int(row["clicks"]),
            "impressions": int(row["impressions"]),
            "ctr": float(row["ctr"]),
            # Discover and Google News rows carry no position (seen live 2026-12-08): the surfaces have no ranking.
            "avg_position": float(row["position"]) if "position" in row else None,
        }
        for row in response.json().get("rows", [])
    ]


async def store_surface_rows(db: AsyncSession, project_id: uuid.UUID, rows: list[dict]) -> int:
    if not rows:
        return 0
    statement = insert(TrafficSurfaceDaily).values([{**r, "project_id": project_id} for r in rows])
    await db.execute(
        statement.on_conflict_do_update(
            constraint="uq_traffic_surface_daily",
            set_={c: statement.excluded[c] for c in ("clicks", "impressions", "ctr", "avg_position")},
        )
    )
    await db.commit()
    return len(rows)


async def pull_extras(db: AsyncSession, project, http_session, today: date, days: int) -> dict:
    """Breakdowns and surfaces for one project. Returns {"rows": n, "notes": [...]}. Failures here are reported as
    notes, never as a failed traffic pull: they must not raise `pull_failed` or hide the core totals."""
    rows, notes = 0, []
    if project.ga4_property_id:
        try:
            data = await asyncio.to_thread(fetch_all_breakdowns, http_session, project.ga4_property_id, today - timedelta(days=days), today)
            rows += await store_breakdowns(db, project.id, data)
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            notes.append(f"GA4 breakdown: {type(exc).__name__}: {exc}"[:300])
    if project.gsc_site_url:
        end = today - timedelta(days=GSC_LAG_DAYS)
        for surface in SURFACES:
            try:
                data = await asyncio.to_thread(fetch_surface_daily, http_session, project.gsc_site_url, end - timedelta(days=days), end, surface)
                rows += await store_surface_rows(db, project.id, data)
            except Exception as exc:  # noqa: BLE001
                await db.rollback()
                notes.append(f"Search Console {surface}: {type(exc).__name__}: {exc}"[:300])
    return {"rows": rows, "notes": notes}
