"""Dated reports for token callers (REST /api/v1 and MCP): the same builders the owner's Reports page uses, scoped to
one project the token may see. Agents use them to answer "when did this drop start?"."""
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.mcp_server.service import McpToolError, _plain, find_project
from app.reports import builders
from app.reports.catalog import BY_NAME, CATALOG, GRANULARITIES, NAMES
from app.reports.compare import compare_reports

DEFAULT_ROW_LIMIT = 500
MAX_ROW_LIMIT = 5000


def parse_day(value: str | date | None, name: str, today: date) -> date:
    if value is None or value == "":
        return today
    try:
        day = value if isinstance(value, date) else date.fromisoformat(value)
    except ValueError as exc:
        raise McpToolError(f"{name} must be an ISO date like 2026-10-18") from exc
    if day > today + timedelta(days=1):
        raise McpToolError(f"{name} cannot be in the future")
    return min(day, today)


def _check(name: str, granularity: str) -> None:
    if name not in BY_NAME:
        raise McpToolError(f"Unknown report {name!r}; choose one of {', '.join(NAMES)}")
    if granularity not in GRANULARITIES:
        raise McpToolError(f"granularity must be one of: {', '.join(GRANULARITIES)}")


def _cap(limit: int) -> int:
    return max(1, min(limit, MAX_ROW_LIMIT))


def list_reports() -> dict:
    return {
        "reports": [{"name": s.name, "label": s.label, "blurb": s.blurb, "kind": s.kind, "compare_keys": list(s.keys), "history": s.history} for s in CATALOG],
        "granularities": list(GRANULARITIES),
        "note": "Every report answers for a UTC date (as_of). meta.basis says whether the answer is current, stored or reconstructed; a date before history returns an explicit note, not zeros.",
    }


async def get_report(
    db: AsyncSession, slug: str, name: str, as_of: str | date | None = None, days: int = builders.DEFAULT_TRAFFIC_DAYS,
    granularity: str = "total", weeks: int = builders.DEFAULT_DIGEST_WEEKS, limit: int = DEFAULT_ROW_LIMIT,
) -> dict:
    _check(name, granularity)
    project = await find_project(db, slug)
    today = builders.today_utc()
    day = parse_day(as_of, "as_of", today)
    days = max(1, min(days, builders.MAX_TRAFFIC_DAYS))
    weeks = max(1, min(weeks, builders.MAX_DIGEST_WEEKS))
    report = (await builders.build(db, [project], name, builders.Params(as_of=day, today=today, granularity=granularity, days=days, weeks=weeks))).as_dict()
    limit = _cap(limit)
    if len(report["rows"]) > limit:
        report["meta"] = {**report["meta"], "truncated": True, "total_rows": len(report["rows"]), "returned_rows": limit}
        report["rows"] = report["rows"][:limit]
    return _plain(report)


async def compare_report(
    db: AsyncSession, slug: str, name: str, a: str | date, b: str | date, changed_only: bool = False,
    days: int = builders.DEFAULT_TRAFFIC_DAYS, granularity: str = "total", limit: int = DEFAULT_ROW_LIMIT,
) -> dict:
    _check(name, granularity)
    project = await find_project(db, slug)
    today = builders.today_utc()
    day_a, day_b = parse_day(a, "a", today), parse_day(b, "b", today)
    days = max(1, min(days, builders.MAX_TRAFFIC_DAYS))
    latest_only = name == "digest"
    report_a = await builders.build(db, [project], name, builders.Params(as_of=day_a, today=today, granularity=granularity, days=days, weeks=1, latest_week_only=latest_only))
    report_b = await builders.build(db, [project], name, builders.Params(as_of=day_b, today=today, granularity=granularity, days=days, weeks=1, latest_week_only=latest_only))
    result = compare_reports(report_a, report_b, BY_NAME[name].keys, changed_only)
    result["meta"] = {
        "a": report_a.meta,
        "b": report_b.meta,
        "notes": [n for n in (report_a.meta.get("note"), report_b.meta.get("note")) if n],
        "change_column": "new = only at B, gone = only at A. For positions a negative delta means the page moved up.",
    }
    limit = _cap(limit)
    if len(result.get("rows", [])) > limit:
        result["meta"].update({"truncated": True, "total_rows": len(result["rows"]), "returned_rows": limit})
        result["rows"] = result["rows"][:limit]
    return _plain(result)
