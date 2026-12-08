import pytest

from app.collector.alerts import evaluate, overall_severity, pull_failed_alert


def _trend(recent: int, prior: int) -> dict:
    return {"recent": recent, "prior": prior, "pct_change": round((recent - prior) / prior * 100, 1) if prior else None}


def _summary(clicks=None, impressions=None, sessions=None, position=(None, None)) -> dict:
    return {
        "clicks": clicks,
        "impressions": impressions,
        "sessions": sessions,
        "position": {"recent": position[0], "prior": position[1]},
    }


@pytest.mark.parametrize(
    "recent, prior, expected",
    [
        (100, 100, []),
        (86, 100, []),  # -14%
        (85, 100, ["yellow"]),  # -15% is inclusive
        (66, 100, ["yellow"]),  # -34%
        (65, 100, ["red"]),  # -35% is inclusive
        (0, 100, ["red"]),
        (150, 100, []),
        (2, 29, []),  # big drop on tiny volume: below MIN_PRIOR_CLICKS
        (14, 30, ["red"]),  # exactly MIN_PRIOR_CLICKS is evaluated
    ],
)
def test_clicks_thresholds_and_volume_guard(recent, prior, expected):
    alerts = evaluate(_summary(clicks=_trend(recent, prior)))
    assert [a["severity"] for a in alerts] == expected


def test_clicks_message():
    (alert,) = evaluate(_summary(clicks=_trend(60, 100)))
    assert alert["message"] == "Organic clicks down 40% week-over-week"


def _drop(recent, baseline) -> dict:
    return {"recent_daily": recent, "baseline_daily": baseline}


def test_impressions_collapse_is_red_and_keeps_its_kind():
    summary = _summary(impressions=_trend(0, 0))
    summary["impressions_drop"] = _drop([0, 0, 0, 0, 0, 0, 0], 90.0)
    (alert,) = evaluate(summary)
    assert alert["kind"] == "zero_impressions" and alert["severity"] == "red"
    assert "collapsed" in alert["message"] and "not proof" in alert["message"]


@pytest.mark.parametrize(
    ("recent", "baseline"),
    [
        ([0, 0, 0, 0, 0, 0, 50], 90.0),  # one healthy day in the week
        ([4, 4, 4, 4, 4, 4, 4], 90.0),  # mean 4.0 is 4.4% of baseline: trips (see FIRES below)
        ([0, 0, 0, 0, 0, 0, 0], 4.0),  # a baseline under 5/day is too small to mean anything
        ([5, 5, 5, 5, 5, 5, 5], 90.0),  # 5.6%: not a collapse
        ([0, 0, 0, 0, 0, 0, 30], 400.0),  # mean 4.3 is under 5%, but a 30-impression day is 7.5% of baseline... still allowed
    ],
)
def test_impressions_collapse_boundaries(recent, baseline):
    summary = _summary(impressions=_trend(sum(recent), 0))
    summary["impressions_drop"] = _drop(recent, baseline)
    kinds = [a["kind"] for a in evaluate(summary)]
    fires = recent in ([4, 4, 4, 4, 4, 4, 4], [0, 0, 0, 0, 0, 0, 30])
    assert ("zero_impressions" in kinds) == fires


def test_stray_impressions_in_the_last_week_do_not_suppress_it():
    # futboltrivia, 2026-11-19, from the real stored rows: [3,0,0,1,0,0,0] against a 53.5/day baseline.
    summary = _summary(impressions=_trend(4, 0))
    summary["impressions_drop"] = _drop([3, 0, 0, 1, 0, 0, 0], 53.5)
    assert "zero_impressions" in [a["kind"] for a in evaluate(summary)]


def test_one_spike_day_is_not_a_collapse():
    summary = _summary(impressions=_trend(40, 0))
    summary["impressions_drop"] = _drop([0, 0, 0, 0, 0, 0, 40], 900.0)  # mean 5.7 = 0.6% of baseline, but one day is 4.4%...
    assert "zero_impressions" in [a["kind"] for a in evaluate(summary)]
    summary["impressions_drop"] = _drop([0, 0, 0, 0, 0, 0, 200], 900.0)  # day at 22% of baseline: the site is not dead
    assert "zero_impressions" not in [a["kind"] for a in evaluate(summary)]


def test_no_impressions_history_is_not_an_alert():
    assert evaluate(_summary(impressions=_trend(0, 0))) == []


@pytest.mark.parametrize(
    "recent, prior, prior_impressions, expected",
    [
        (13.0, 10.0, 1000, []),  # exactly 3 worse is not "more than 3"
        (13.1, 10.0, 1000, ["yellow"]),
        (5.0, 10.0, 1000, []),  # improved
        (20.0, 10.0, 99, []),  # too few impressions to trust the average
        (None, 10.0, 1000, []),
    ],
)
def test_position_worsening(recent, prior, prior_impressions, expected):
    summary = _summary(impressions=_trend(500, prior_impressions), position=(recent, prior))
    assert [a["severity"] for a in evaluate(summary)] == expected


def test_tracking_broken_rule():
    summary = _summary(clicks=_trend(50, 50), sessions=_trend(0, 40))
    (alert,) = evaluate(summary)
    assert alert["severity"] == "yellow"
    assert alert["message"] == "GA4 shows no sessions while Search Console shows clicks (tracking tag may be broken)"


@pytest.mark.parametrize(
    "clicks, sessions",
    [
        (_trend(0, 50), _trend(0, 40)),  # no clicks either: not suspicious
        (_trend(50, 50), _trend(10, 40)),  # sessions exist
        (_trend(50, 50), None),  # GA4 not collected
        (None, _trend(0, 40)),  # GSC not collected
    ],
)
def test_tracking_broken_rule_stays_quiet(clicks, sessions):
    alerts = [a for a in evaluate(_summary(clicks=clicks, sessions=sessions)) if "tracking" in a["message"]]
    assert alerts == []


def test_pull_failed_alert_truncates_error():
    alert = pull_failed_alert("x" * 1000)
    assert alert["severity"] == "yellow"
    assert alert["message"].startswith("Traffic pull failed: xxx")
    assert len(alert["message"]) < 260


@pytest.mark.parametrize(
    "severities, expected",
    [([], "green"), (["yellow"], "yellow"), (["yellow", "red"], "red"), (["red", "yellow"], "red")],
)
def test_overall_severity(severities, expected):
    assert overall_severity([{"severity": s, "message": ""} for s in severities]) == expected


def test_configured_project_with_no_rows_is_no_data_not_green():
    (alert,) = evaluate(_summary())
    assert alert["kind"] == "no_data" and alert["severity"] == "yellow"
    assert overall_severity([alert]) == "yellow"


def test_dormant_project_with_no_rows_does_not_alert():
    assert evaluate(_summary(), expect_data=False) == []


def test_any_data_at_all_means_not_no_data():
    assert evaluate(_summary(sessions=_trend(5, 5))) == []


def test_every_alert_has_a_kind():
    summary = _summary(clicks=_trend(10, 100), impressions=_trend(0, 500), sessions=_trend(0, 5), position=(20.0, 5.0))
    summary["impressions_drop"] = _drop([0] * 7, 80.0)
    alerts = evaluate(summary) + [pull_failed_alert("x")]
    assert {a["kind"] for a in alerts} == {"clicks_drop", "zero_impressions", "sessions_zero_clicks_nonzero", "position_worse", "pull_failed"}
