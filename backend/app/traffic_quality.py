"""Traffic quality: GA4 channels, country/landing-page engagement, the "suspected bot share" heuristic, the
`sessions_low_quality` alert rule, and Search Console surfaces (Discover, Google News).

Everything here reads rows the collector stored (ga4_breakdown, traffic_surface_daily); nothing calls Google.

HEURISTIC, NOT PROOF. GA4 aggregates sessions; it cannot say who or what produced one. A row (country x channel) is
"low quality" when BOTH its engagement rate and its average session duration are below the thresholds below. That
pattern (browser-like hits that leave at once, with no referrer) is typical of automated traffic but also of
tracking-tag misfires and genuinely uninterested visitors. Treat `suspected_bot_share` as a prompt to look at server
logs, not as a count of bots.

GA4 caveats: GA4 may apply thresholding to hide small counts and uses sampling for some large queries; at the volumes
these sites have, expect "(other)" rows and small differences from the GA4 UI. Dates are in the property's time zone.
"""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.mcp_server.service import McpToolError, _plain, find_project
from app.models.indexing import Ga4Breakdown, TrafficSurfaceDaily
from app.models.project import Project

# ---- documented thresholds (change them here and in HELM_AGENT_GUIDE.md together) ----
LOW_ENGAGEMENT_RATE = 0.15  # a row is low quality when engaged sessions / sessions is below this ...
LOW_AVG_DURATION_SECONDS = 10.0  # ... and its average session duration is below this (GA4 counts a session as engaged at 10 s)
MIN_ROW_SESSIONS = 5  # smaller rows are too noisy to classify; they still count in the denominator
# ---- sessions_low_quality alert ----
ALERT_WINDOW_DAYS = 14
ALERT_MIN_SESSIONS_PER_DAY = 50  # average over the window; below this the share is too noisy to alert on
ALERT_BOT_SHARE = 0.5  # suspected_bot_share above this fires the alert ...
ALERT_DIRECT_SHARE = 0.6  # ... or Direct above this share of sessions ...
ALERT_DIRECT_ENGAGEMENT = 0.2  # ... with an engagement rate below this

MAX_DAYS = 365
TOP_SOURCE_MEDIUM = 20
TOP_COUNTRIES = 25
TOP_LANDING_PAGES = 50
TOP_LOW_COMBINATIONS = 5
SURFACES = ("web", "discover", "news")

CAVEATS = (
    "GA4 aggregates only: no per-visitor data. GA4 may threshold small counts and sample large queries, so low-volume "
    "sites can show '(other)' rows and totals that differ slightly from the GA4 UI."
)


def _rate(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def is_low_quality(sessions: int, engaged: int, duration: float) -> bool:
    """The documented row test; rows under MIN_ROW_SESSIONS are never classified."""
    if sessions < MIN_ROW_SESSIONS:
        return False
    return engaged / sessions < LOW_ENGAGEMENT_RATE and duration / sessions < LOW_AVG_DURATION_SECONDS


def _sum_rows(rows, key_fn) -> dict:
    """Sums rows (objects or dicts with sessions/engaged_sessions/duration_seconds) by key_fn(row)."""
    out: dict = defaultdict(lambda: {"sessions": 0, "engaged": 0, "duration": 0.0})
    for r in rows:
        g = r if isinstance(r, dict) else {"sessions": r.sessions, "engaged_sessions": r.engaged_sessions, "duration_seconds": r.duration_seconds, "key": r.key, "channel": r.channel, "metric_date": r.metric_date}
        bucket = out[key_fn(g)]
        bucket["sessions"] += g["sessions"]
        bucket["engaged"] += g["engaged_sessions"]
        bucket["duration"] += g["duration_seconds"]
    return out


def suspected_bot_share(country_channel_totals: dict) -> float | None:
    """Share of sessions that sit in low-quality (country, channel) rows. None when there are no sessions."""
    total = sum(v["sessions"] for v in country_channel_totals.values())
    if not total:
        return None
    flagged = sum(v["sessions"] for v in country_channel_totals.values() if is_low_quality(v["sessions"], v["engaged"], v["duration"]))
    return round(flagged / total, 4)


def quality_summary(channel_rows, country_channel_rows, days: int) -> dict | None:
    """What the alert rule needs, from the last `days` days of stored rows. None when nothing was stored."""
    channels = _sum_rows(channel_rows, lambda g: g["key"])
    total = sum(v["sessions"] for v in channels.values())
    if not total:
        return None
    direct = channels.get("Direct", {"sessions": 0, "engaged": 0, "duration": 0.0})
    return {
        "days": days,
        "sessions": total,
        "sessions_per_day": round(total / days, 1),
        "suspected_bot_share": suspected_bot_share(_sum_rows(country_channel_rows, lambda g: (g["key"], g["channel"]))),
        "direct_share": round(direct["sessions"] / total, 4),
        "direct_engagement_rate": _rate(direct["engaged"], direct["sessions"]),
    }


def evaluate_quality(summary: dict | None) -> dict | None:
    """`sessions_low_quality` (yellow). Fires when sessions are meaningful (>= ALERT_MIN_SESSIONS_PER_DAY a day on average
    over ALERT_WINDOW_DAYS days) AND either suspected_bot_share > ALERT_BOT_SHARE, or Direct is > ALERT_DIRECT_SHARE of
    sessions with an engagement rate < ALERT_DIRECT_ENGAGEMENT."""
    if not summary or summary["sessions_per_day"] < ALERT_MIN_SESSIONS_PER_DAY:
        return None
    bot = summary["suspected_bot_share"]
    direct_engagement = summary["direct_engagement_rate"]
    reasons = []
    if bot is not None and bot > ALERT_BOT_SHARE:
        reasons.append(f"{bot:.0%} of sessions are in low-engagement country/channel rows")
    if summary["direct_share"] > ALERT_DIRECT_SHARE and direct_engagement is not None and direct_engagement < ALERT_DIRECT_ENGAGEMENT:
        reasons.append(f"Direct is {summary['direct_share']:.0%} of sessions with {direct_engagement:.0%} engagement")
    if not reasons:
        return None
    return {
        "kind": "sessions_low_quality",
        "severity": "yellow",
        "message": f"GA4 sessions look low quality over {summary['days']} days ({summary['sessions_per_day']:.0f}/day): " + "; ".join(reasons) + ". Heuristic; check server logs.",
        "details": summary,
    }


# ------------------------------------------------------------------ readers


async def _window(db: AsyncSession, project: Project, days: int) -> tuple[date, date]:
    if not project.ga4_property_id:
        raise McpToolError("This project has no GA4 property configured, so there is no channel data.")
    if not 1 <= days <= MAX_DAYS:
        raise McpToolError(f"days must be between 1 and {MAX_DAYS}")
    newest = (await db.execute(select(func.max(Ga4Breakdown.metric_date)).where(Ga4Breakdown.project_id == project.id, Ga4Breakdown.kind == "channel"))).scalar_one()
    if newest is None:
        raise McpToolError(
            "No GA4 channel data is stored for this project yet. The collector pulls it daily; if it stays empty, check that the "
            "Helm service account has Viewer access to the GA4 property and that the property id is right."
        )
    return newest - timedelta(days=days - 1), newest


async def _rows(db: AsyncSession, project: Project, kind: str, start: date, end: date):
    return (
        await db.execute(
            select(Ga4Breakdown).where(Ga4Breakdown.project_id == project.id, Ga4Breakdown.kind == kind, Ga4Breakdown.metric_date >= start, Ga4Breakdown.metric_date <= end)
        )
    ).scalars().all()


def _metrics(v: dict, total: int) -> dict:
    return {
        "sessions": v["sessions"],
        "share": _rate(v["sessions"], total),
        "engaged_sessions": v["engaged"],
        "engagement_rate": _rate(v["engaged"], v["sessions"]),
        "avg_session_duration_seconds": round(v["duration"] / v["sessions"], 1) if v["sessions"] else None,
    }


async def get_traffic_channels(db: AsyncSession, slug: str, days: int) -> dict:
    return await _channels(db, await find_project(db, slug), days)


async def _channels(db: AsyncSession, project: Project, days: int) -> dict:
    start, end = await _window(db, project, days)
    channel_rows = await _rows(db, project, "channel", start, end)
    totals = _sum_rows(channel_rows, lambda g: g["key"])
    total = sum(v["sessions"] for v in totals.values())
    channels = [{"channel": k, **_metrics(v, total)} for k, v in sorted(totals.items(), key=lambda kv: -kv[1]["sessions"])]
    sm = _sum_rows(await _rows(db, project, "source_medium", start, end), lambda g: g["key"])
    source_medium = [{"source_medium": k, **_metrics(v, total)} for k, v in sorted(sm.items(), key=lambda kv: -kv[1]["sessions"])[:TOP_SOURCE_MEDIUM]]
    daily: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for r in channel_rows:
        daily[r.key][r.metric_date] += r.sessions
    series = {ch: [{"date": d, "sessions": n} for d, n in sorted(days_.items())] for ch, days_ in daily.items()}
    return _plain(
        {
            "project": project.slug,
            "ga4_property": project.ga4_property_id,
            "range": {"start": start, "end": end, "days": days},
            "total_sessions": total,
            "channels": channels,
            "source_medium": source_medium,
            "daily_by_channel": series,
            "caveats": CAVEATS,
        }
    )


async def get_traffic_quality(db: AsyncSession, slug: str, days: int) -> dict:
    return await _quality(db, await find_project(db, slug), days)


async def _quality(db: AsyncSession, project: Project, days: int) -> dict:
    start, end = await _window(db, project, days)
    country_rows = await _rows(db, project, "country_channel", start, end)
    landing_rows = await _rows(db, project, "landing_channel", start, end)
    if not country_rows and not landing_rows:
        raise McpToolError("GA4 returned channel totals but no country or landing-page rows for this window; try a longer `days`.")

    def table(rows, label: str, limit: int) -> list[dict]:
        by_key = _sum_rows(rows, lambda g: g["key"])
        by_channel = _sum_rows(rows, lambda g: (g["key"], g["channel"]))
        top_channel: dict[str, tuple[str, int]] = {}
        for (key, channel), v in by_channel.items():
            if key not in top_channel or v["sessions"] > top_channel[key][1]:
                top_channel[key] = (channel, v["sessions"])
        total = sum(v["sessions"] for v in by_key.values())
        out = []
        for key, v in sorted(by_key.items(), key=lambda kv: -kv[1]["sessions"])[:limit]:
            out.append({label: key, **_metrics(v, total), "top_channel": top_channel[key][0], "low_quality": is_low_quality(v["sessions"], v["engaged"], v["duration"])})
        return out

    combos = _sum_rows(country_rows, lambda g: (g["key"], g["channel"]))
    total_sessions = sum(v["sessions"] for v in combos.values())
    low = sorted(
        (
            {"country": k[0], "channel": k[1], "sessions": v["sessions"], "low_engagement_sessions": v["sessions"] - v["engaged"], "engagement_rate": _rate(v["engaged"], v["sessions"])}
            for k, v in combos.items()
        ),
        key=lambda r: -r["low_engagement_sessions"],
    )[:TOP_LOW_COMBINATIONS]
    return _plain(
        {
            "project": project.slug,
            "ga4_property": project.ga4_property_id,
            "range": {"start": start, "end": end, "days": days},
            "total_sessions": total_sessions,
            "suspected_bot_share": suspected_bot_share(combos),
            "heuristic": {
                "note": "A heuristic, not proof: the share of sessions in country/channel rows whose engagement rate AND average duration are both below these thresholds.",
                "engagement_rate_below": LOW_ENGAGEMENT_RATE,
                "avg_duration_seconds_below": LOW_AVG_DURATION_SECONDS,
                "min_row_sessions": MIN_ROW_SESSIONS,
            },
            "countries": table(country_rows, "country", TOP_COUNTRIES),
            "landing_pages": table(landing_rows, "landing_page", TOP_LANDING_PAGES),
            "top_low_engagement_combinations": low,
            "caveats": CAVEATS,
        }
    )


async def get_traffic_sources(db: AsyncSession, project: Project, days: int) -> dict:
    """Channels and countries in one answer, for the web UI. The caller has already checked access to `project`."""
    channels = await _channels(db, project, days)
    try:
        quality = await _quality(db, project, days)
    except McpToolError:  # channel totals without country rows: still worth showing
        quality = None
    # The window asked for can be longer than what has been collected; say where the data really begins.
    first = (
        await db.execute(select(func.min(Ga4Breakdown.metric_date)).where(Ga4Breakdown.project_id == project.id, Ga4Breakdown.kind == "channel"))
    ).scalar_one()
    return _plain(
        {
            "available": True,
            "range": channels["range"],
            "data_from": first,
            "total_sessions": channels["total_sessions"],
            "channels": channels["channels"],
            "source_medium": channels["source_medium"],
            "daily_by_channel": channels["daily_by_channel"],
            "countries": quality["countries"] if quality else [],
            "suspected_bot_share": quality["suspected_bot_share"] if quality else None,
        }
    )


async def alert_summary(db: AsyncSession, project: Project, today: date) -> dict | None:
    """The input for evaluate_quality, from the last ALERT_WINDOW_DAYS days stored (None: no GA4 or no rows)."""
    if not project.ga4_property_id:
        return None
    start = today - timedelta(days=ALERT_WINDOW_DAYS - 1)
    channel = await _rows(db, project, "channel", start, today)
    country = await _rows(db, project, "country_channel", start, today)
    return quality_summary(channel, country, ALERT_WINDOW_DAYS)


async def get_surface_traffic(db: AsyncSession, project: Project, surface: str, days: int) -> dict:
    """Discover / Google News daily totals, or an explicit empty answer: never zeros that look like data."""
    newest = (
        await db.execute(select(func.max(TrafficSurfaceDaily.metric_date)).where(TrafficSurfaceDaily.project_id == project.id, TrafficSurfaceDaily.surface == surface))
    ).scalar_one()
    rows = (
        []
        if newest is None
        else (
            await db.execute(
                select(TrafficSurfaceDaily).where(
                    TrafficSurfaceDaily.project_id == project.id,
                    TrafficSurfaceDaily.surface == surface,
                    TrafficSurfaceDaily.metric_date > newest - timedelta(days=days),
                )
            )
        ).scalars().all()
    )
    label = "Discover" if surface == "discover" else "Google News (news.google.com and the Google News app)"
    if not rows:
        return _plain(
            {
                "project": project.slug,
                "surface": surface,
                "days": 0,
                "totals": None,
                "daily": [],
                "note": f"Search Console has returned no {label} data for this property. That means the site has no {label} impressions in the "
                "stored period (or the collector has not pulled it yet), not zero clicks. Discover has no query-level data in Helm: daily totals only.",
            }
        )
    rows = sorted(rows, key=lambda r: r.metric_date)
    # Live (2026-12-08), Search Console answers these surfaces with a zero row for every day, not with no rows.
    if not any(r.clicks or r.impressions for r in rows):
        return _plain(
            {
                "project": project.slug,
                "surface": surface,
                "through": rows[-1].metric_date,
                "days": len(rows),
                "totals": {"clicks": 0, "impressions": 0},
                "daily": [],
                "note": f"No {label} impressions: Search Console reports zero for all {len(rows)} stored days from {rows[0].metric_date.isoformat()} "
                f"to {rows[-1].metric_date.isoformat()}. The daily list is left out because every entry is zero.",
            }
        )
    return _plain(
        {
            "project": project.slug,
            "surface": surface,
            "through": rows[-1].metric_date,
            "days": len(rows),
            "totals": {"clicks": sum(r.clicks for r in rows), "impressions": sum(r.impressions for r in rows)},
            "daily": [{"date": r.metric_date, "clicks": r.clicks, "impressions": r.impressions, "ctr": r.ctr, "position": r.avg_position} for r in rows],
            "note": "A day without impressions is listed with zeros or left out by Search Console; either way it had none. Position is null: these surfaces have no ranking.",
        }
    )
