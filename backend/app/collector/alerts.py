from app import traffic_quality

CLICKS_DROP_YELLOW = 15  # percent, week-over-week
CLICKS_DROP_RED = 35
# A 60% drop from 8 clicks to 3 is noise, not a trend.
MIN_PRIOR_CLICKS = 30
POSITION_WORSE_BY = 3
# Average position on a handful of impressions swings wildly.
MIN_PRIOR_IMPRESSIONS_FOR_POSITION = 100
MAX_ERROR_CHARS = 200
# zero_impressions: fires when the last 7 days average below 5% of the best trailing 28-day daily mean seen in the
# preceding 120 days, with no single day at or above 20% of it, and that baseline is at least 5 impressions a day (below
# that the site is too small for "collapse" to mean anything: bonbargains and computeracademichelp get a handful a
# week). It stays open until impressions recover.
IMPRESSIONS_COLLAPSE_FRACTION = 0.05
IMPRESSIONS_MAX_DAY_FRACTION = 0.20
IMPRESSIONS_MIN_BASELINE_DAILY = 5

_ORDER = {"green": 0, "yellow": 1, "red": 2}


def evaluate(summary: dict, expect_data: bool = True, quality: dict | None = None) -> list[dict]:
    """Every alert carries a stable `kind`, which is what the alert-event state machine keys on.

    `expect_data=False` is for a project the owner marked as dormant: no rows is then not an alert.
    """
    alerts: list[dict] = []
    clicks = summary.get("clicks")
    impressions = summary.get("impressions")
    sessions = summary.get("sessions")
    position = summary.get("position") or {}

    # A project whose Search Console days all went missing still has history (impressions_drop): that is a collapse
    # to judge below, not "no data".
    if clicks is None and impressions is None and sessions is None and not summary.get("impressions_drop"):
        # A configured project with no rows at all is not "green": nothing has been measured.
        if expect_data:
            alerts.append({"kind": "no_data", "severity": "yellow", "message": "No traffic data collected for this project yet"})
        return alerts

    if clicks and clicks["pct_change"] is not None and clicks["prior"] >= MIN_PRIOR_CLICKS:
        pct = clicks["pct_change"]
        if pct <= -CLICKS_DROP_RED:
            alerts.append({"kind": "clicks_drop", "severity": "red", "message": f"Organic clicks down {abs(pct):.0f}% week-over-week"})
        elif pct <= -CLICKS_DROP_YELLOW:
            alerts.append({"kind": "clicks_drop", "severity": "yellow", "message": f"Organic clicks down {abs(pct):.0f}% week-over-week"})

    drop = summary.get("impressions_drop")
    if drop and drop["baseline_daily"] >= IMPRESSIONS_MIN_BASELINE_DAILY:
        peak, today_level = drop["baseline_daily"], sum(drop["recent_daily"]) / len(drop["recent_daily"])
        # Judged on the 7-day mean, not each day: futboltrivia on 2026-11-19 had [3,0,0,1,0,0,0], and a stray 3 is
        # above 5% of a 53/day baseline, which a per-day test would have let suppress the alert. One spike day is
        # still not a collapse, hence the per-day cap.
        if today_level < peak * IMPRESSIONS_COLLAPSE_FRACTION and max(drop["recent_daily"]) < peak * IMPRESSIONS_MAX_DAY_FRACTION:
            alerts.append(
                {
                    "kind": "zero_impressions",  # kept for continuity with stored events and notifications
                    "severity": "red",
                    "message": f"Search impressions collapsed: the last 7 days average {today_level:.1f}/day, under {IMPRESSIONS_COLLAPSE_FRACTION:.0%} "
                    f"of the {peak:.0f}/day baseline. Possible deindexing; not proof",
                    "details": drop,
                }
            )

    recent_position, prior_position = position.get("recent"), position.get("prior")
    if (
        recent_position is not None
        and prior_position is not None
        and impressions
        and impressions["prior"] >= MIN_PRIOR_IMPRESSIONS_FOR_POSITION
        and recent_position - prior_position > POSITION_WORSE_BY
    ):
        alerts.append(
            {
                "kind": "position_worse",
                "severity": "yellow",
                "message": f"Average search position worsened from {prior_position:.1f} to {recent_position:.1f}",
            }
        )

    if sessions and sessions["recent"] == 0 and clicks and clicks["recent"] > 0:
        alerts.append(
            {
                "kind": "sessions_zero_clicks_nonzero",
                "severity": "yellow",
                "message": "GA4 shows no sessions while Search Console shows clicks (tracking tag may be broken)",
            }
        )

    low_quality = traffic_quality.evaluate_quality(quality)
    if low_quality:
        alerts.append(low_quality)

    return alerts


def pull_failed_alert(error: str) -> dict:
    return {"kind": "pull_failed", "severity": "yellow", "message": f"Traffic pull failed: {error[:MAX_ERROR_CHARS]}"}


def overall_severity(alerts: list[dict]) -> str:
    return max((a["severity"] for a in alerts), key=_ORDER.__getitem__, default="green")
