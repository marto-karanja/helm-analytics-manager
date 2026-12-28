from app.core.config import settings
from tests.test_traffic_quality import make_project

TOKEN = {"Authorization": f"Bearer {settings.sync_token}"}


async def _sync(client, project, **schedule):
    item = {
        "slug": project.slug,
        "name": project.name,
        "url": "https://example.com",
        "metrics": {
            "total_articles_written": 3,
            "backlog_count": 1,
            "blocked_count": 0,
            "oldest_backlog_age_days": 1,
            "last_published_at": None,
            "last_7_runs": [],
            "schedule": {"days": [0, 3], "times": ["12:00"], "mode": "next", "per_run": 1, **schedule},
        },
        "pipeline_alert_severity": "green",
        "pipeline_alert_messages": [],
    }
    response = await client.post("/api/sync", json={"pipelines": [item], "portfolio": []}, headers=TOKEN)
    assert response.status_code == 202


async def test_history_gets_a_row_only_when_the_schedule_changes(auth_client):
    p = await make_project()
    url = f"/api/projects/{p.id}/schedule"
    await _sync(auth_client, p)
    await _sync(auth_client, p, weekly=[1, 2])
    assert len((await auth_client.get(url)).json()["history"]) == 1

    await _sync(auth_client, p, days=[0, 2, 4])
    body = (await auth_client.get(url)).json()
    assert [v["days"] for v in body["history"]] == [[0, 2, 4], [0, 3]]
    assert body["current"]["days"] == [0, 2, 4]


async def test_change_is_requested_replaced_and_reported(auth_client):
    p = await make_project()
    url = f"/api/projects/{p.id}/schedule"
    change = {"days": [4, 0, 0], "times": ["14:00"]}
    assert (await auth_client.post(f"{url}/changes", json=change)).status_code == 409  # nothing synced yet

    await _sync(auth_client, p, gate=[0, 2, 4], earliest="13:35")
    assert (await auth_client.post(f"{url}/changes", json={**change, "days": [1]})).status_code == 422
    assert (await auth_client.post(f"{url}/changes", json={**change, "times": ["09:00"]})).status_code == 422
    assert (await auth_client.post(f"{url}/changes", json={**change, "times": ["25:00"]})).status_code == 422

    assert (await auth_client.post(f"{url}/changes", json=change)).status_code == 201
    assert (await auth_client.post(f"{url}/changes", json=change)).status_code == 201

    agent = "/api/sync/schedule-changes"
    assert (await auth_client.get(agent, headers={"Authorization": "Bearer wrong"})).status_code == 401
    pending = [c for c in (await auth_client.get(agent, headers=TOKEN)).json() if c["slug"] == p.slug]
    assert len(pending) == 1 and pending[0]["days"] == [0, 4]

    result = f"{agent}/{pending[0]['id']}/result"
    assert (await auth_client.post(result, json={"status": "applied"}, headers=TOKEN)).status_code == 204
    assert (await auth_client.post(result, json={"status": "applied"}, headers=TOKEN)).status_code == 404
    assert [c["status"] for c in (await auth_client.get(url)).json()["changes"]] == ["applied", "cancelled"]

    await auth_client.post(f"{url}/changes", json=change)
    assert (await auth_client.delete(f"{url}/changes")).status_code == 204
    assert (await auth_client.get(url)).json()["changes"][0]["status"] == "cancelled"
