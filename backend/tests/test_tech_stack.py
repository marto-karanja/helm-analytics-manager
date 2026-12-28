from tests.test_traffic_quality import make_project


async def test_tech_stack_is_empty_then_saved_and_cleared(auth_client):
    p = await make_project()
    url = f"/api/projects/{p.id}"
    assert (await auth_client.get(url)).json()["tech_stack"] == []

    item = {"category": "cms", "name": "  WordPress ", "version": "6.8"}
    saved = await auth_client.patch(url, json={"tech_stack": [item]})
    assert saved.status_code == 200
    assert saved.json()["tech_stack"] == [{"category": "cms", "name": "WordPress", "version": "6.8", "notes": None}]

    # Saving another field leaves the stack alone.
    await auth_client.patch(url, json={"goals": "x"})
    assert (await auth_client.get(url)).json()["tech_stack"][0]["name"] == "WordPress"

    assert (await auth_client.patch(url, json={"tech_stack": []})).json()["tech_stack"] == []


async def test_tech_stack_rejects_bad_items(auth_client):
    p = await make_project()
    for bad in ([{"name": "  "}], [{"name": "x", "category": "nope"}], [{"name": "x"}] * 61):
        assert (await auth_client.patch(f"/api/projects/{p.id}", json={"tech_stack": bad})).status_code == 422
