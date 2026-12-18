from datetime import timezone

import pytest
from geoalchemy2.shape import to_shape
from pydantic import ValidationError

from core.dependencies import admin_function, viewer_function, editor_function
from db import Group, GroupThingAssociation, Thing
from db.engine import session_ctx
from main import app
from schemas import DT_FMT
from schemas.group import ValidateGroup
from tests import (
    client,
    override_authentication,
    cleanup_post_test,
    cleanup_patch_test,
)


@pytest.fixture(scope="module", autouse=True)
def override_authentication_dependency_fixture():

    app.dependency_overrides[admin_function] = override_authentication(
        default={"name": "foobar", "sub": "1234567890"}
    )
    app.dependency_overrides[editor_function] = override_authentication(
        default={"name": "foobar", "sub": "1234567890"}
    )
    app.dependency_overrides[viewer_function] = override_authentication()

    yield

    app.dependency_overrides = {}


# VALIDATION tests =============================================================


def test_project_area_not_topologically_valid():
    wkt = "MULTIPOLYGON(((0 0, 1 1, 2 2, 0 0)))"
    with pytest.raises(
        ValidationError, match="WKT geometry is not topologically valid"
    ):
        ValidateGroup(project_area=wkt)


def test_project_area_invalid_wkt():
    for wkt in [
        "MULTIPOLYGON((0 0, 1 1, 2 2, 0 0))",
        "0 0, 1 1, 2 2, 3 3, 4 5, 0 0",
    ]:
        with pytest.raises(ValidationError, match=r"Invalid WKT geometry: "):
            ValidateGroup(project_area=wkt)


def test_project_area_not_multipolygon():
    for wkt in [
        "POINT (0 0)",
        "LINESTRING (0 0, 1 1, 2 2, 3 3)",
        "POLYGON ((0 0, 1 1, 2 2, 1 2, 0 0))",
    ]:
        with pytest.raises(ValidationError, match="WKT must be a valid MULTIPOLYGON"):
            ValidateGroup(project_area=wkt)


#  ADD tests ======================================================


def test_add_group():
    payload = {
        "release_status": "private",
        "name": "Test Group",
        "description": "This is a test group.",
        "project_area": "MULTIPOLYGON (((0 0, 1 1, 2 2, 3 3, 4 4, 1 2, 0 0)))",
    }
    response = client.post("/group", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert "id" in data
    assert "created_at" in data
    assert data["release_status"] == payload["release_status"]
    assert data["name"] == payload["name"]
    assert data["description"] == payload["description"]
    assert data["project_area"] == payload["project_area"]
    assert data["group_type"] is None
    assert data["start_date"] is None
    assert data["end_date"] is None

    cleanup_post_test(Group, data["id"])


@pytest.fixture
def dated_group_id():
    response = client.post(
        "/group",
        json={
            "name": "Project Dates Test",
            "start_date": "2024-01-01",
            "end_date": "2024-12-31",
        },
    )
    assert response.status_code == 201
    group_id = response.json()["id"]
    try:
        yield group_id
    finally:
        cleanup_post_test(Group, group_id)


@pytest.mark.parametrize(
    "dates",
    [
        {"start_date": "2024-01-01"},
        {"end_date": "2024-12-31"},
        {"start_date": "2024-01-01", "end_date": "2024-12-31"},
        {"start_date": "2024-01-01", "end_date": "2024-01-01"},
    ],
)
def test_create_group_with_project_dates(dates):
    response = client.post("/group", json={"name": "Create Dates", **dates})
    assert response.status_code == 201
    data = response.json()
    try:
        assert data["start_date"] == dates.get("start_date")
        assert data["end_date"] == dates.get("end_date")
    finally:
        cleanup_post_test(Group, data["id"])


@pytest.mark.parametrize("view", ["detail", "list"])
def test_retrieve_group_project_dates(dated_group_id, view):
    if view == "detail":
        data = client.get(f"/group/{dated_group_id}").json()
    else:
        items = client.get("/group", params={"size": 100}).json()["items"]
        data = next(item for item in items if item["id"] == dated_group_id)
    assert (data["start_date"], data["end_date"]) == ("2024-01-01", "2024-12-31")


@pytest.mark.parametrize(
    "payload",
    [
        {"start_date": "2024-02-01"},
        {"end_date": "2024-11-30"},
        {"start_date": "2024-12-31"},
        {"start_date": "2025-01-01", "end_date": "2025-12-31"},
    ],
)
def test_update_group_project_dates(dated_group_id, payload):
    response = client.patch(f"/group/{dated_group_id}", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["start_date"] == payload.get("start_date", "2024-01-01")
    assert data["end_date"] == payload.get("end_date", "2024-12-31")


@pytest.mark.parametrize(
    "payload",
    [{"start_date": None}, {"end_date": None}, {"start_date": None, "end_date": None}],
)
def test_clear_group_project_dates(dated_group_id, payload):
    url = f"/group/{dated_group_id}"
    assert client.patch(url, json=payload).status_code == 200
    data = client.get(url).json()
    assert data["start_date"] == payload.get("start_date", "2024-01-01")
    assert data["end_date"] == payload.get("end_date", "2024-12-31")


@pytest.mark.parametrize("method", ["post", "patch"])
@pytest.mark.parametrize(
    "payload",
    [
        {"start_date": "2024-02-01", "end_date": "2024-01-01"},
        {"start_date": "2024-01-01T00:00:00"},
        {"end_date": "2024-01-01T00:00:00Z"},
    ],
)
def test_project_dates_reject_invalid_input(method, payload, dated_group_id):
    if method == "post":
        response = client.post("/group", json={"name": "Invalid Dates", **payload})
    else:
        response = client.patch(f"/group/{dated_group_id}", json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload", [{"start_date": "2025-01-01"}, {"end_date": "2023-12-31"}]
)
def test_invalid_project_date_update_preserves_data(dated_group_id, payload):
    url = f"/group/{dated_group_id}"
    assert client.patch(url, json=payload).status_code == 422
    data = client.get(url).json()
    assert (data["start_date"], data["end_date"]) == ("2024-01-01", "2024-12-31")


def test_existing_group_has_null_project_dates(group):
    detail = client.get(f"/group/{group.id}").json()
    assert detail["start_date"] is None
    assert detail["end_date"] is None


def test_add_group_with_group_type():
    payload = {
        "release_status": "private",
        "name": "Typed Test Group",
        "group_type": "Monitoring Plan",
    }
    response = client.post("/group", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["group_type"] == "Monitoring Plan"

    with session_ctx() as session:
        stored = session.get(Group, data["id"])
        assert stored.group_type == "Monitoring Plan"

    response = client.get(f"/group/{data['id']}")
    assert response.status_code == 200
    assert response.json()["group_type"] == "Monitoring Plan"

    cleanup_post_test(Group, data["id"])


def test_add_group_invalid_group_type_422():
    payload = {"name": "Bad Type Group", "group_type": "Not A Group Type"}
    response = client.post("/group", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "group_type"]


def test_add_group_same_name_different_group_type():
    first = client.post(
        "/group", json={"name": "Shared Name Group", "group_type": "Monitoring Plan"}
    )
    assert first.status_code == 201
    second = client.post(
        "/group", json={"name": "Shared Name Group", "group_type": "Geographic Area"}
    )
    assert second.status_code == 201
    assert second.json()["group_type"] == "Geographic Area"

    cleanup_post_test(Group, first.json()["id"])
    cleanup_post_test(Group, second.json()["id"])


def test_add_group_duplicate_name_and_group_type_409():
    payload = {"name": "Duplicate Typed Group", "group_type": "Monitoring Plan"}
    first = client.post("/group", json=payload)
    assert first.status_code == 201
    second = client.post("/group", json=payload)
    assert second.status_code == 409

    cleanup_post_test(Group, first.json()["id"])


def test_patch_group_group_type(group):
    payload = {"group_type": "Geographic Area"}
    response = client.patch(f"/group/{group.id}", json=payload)
    assert response.status_code == 200
    assert response.json()["group_type"] == "Geographic Area"

    cleanup_patch_test(Group, payload, group)


def test_patch_group_duplicate_name_and_group_type_409(group):
    other = client.post("/group", json={"name": group.name, "group_type": "Historical"})
    assert other.status_code == 201

    response = client.patch(f"/group/{group.id}", json={"group_type": "Historical"})
    assert response.status_code == 409
    assert response.json()["detail"][0]["loc"] == ["body", "name"]

    cleanup_post_test(Group, other.json()["id"])


# GET tests ======================================================


def test_get_groups(group):
    response = client.get("/group")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == group.id
    assert data["items"][0]["created_at"] == group.created_at.astimezone(
        timezone.utc
    ).strftime(DT_FMT)
    assert data["items"][0]["release_status"] == group.release_status
    assert data["items"][0]["name"] == group.name
    assert data["items"][0]["project_area"] == to_shape(group.project_area).wkt
    assert data["items"][0]["description"] == group.description
    assert data["items"][0]["parent_group_id"] == group.parent_group_id
    assert data["items"][0]["well_count"] == 1


def test_get_groups_well_count_excludes_non_water_wells(
    group, water_well_thing, location, spring_thing
):
    with session_ctx() as session:
        second_well = Thing(
            name="Second Test Well",
            first_visit_date="2023-03-03",
            thing_type="water well",
            release_status="draft",
            well_depth=10,
            hole_depth=10,
            well_casing_diameter=5.0,
            well_casing_depth=10.0,
        )
        session.add(second_well)
        session.commit()
        session.refresh(second_well)

        for thing_id in (second_well.id, spring_thing.id):
            session.add(GroupThingAssociation(group_id=group.id, thing_id=thing_id))
        session.commit()

    response = client.get("/group")
    assert response.status_code == 200
    data = response.json()
    item = next(item for item in data["items"] if item["id"] == group.id)
    assert item["well_count"] == 2


def test_get_groups_well_count_zero_without_associations():
    payload = {
        "release_status": "private",
        "name": "Empty Project Group",
        "description": "No associated wells.",
    }
    create_response = client.post("/group", json=payload)
    assert create_response.status_code == 201
    group_id = create_response.json()["id"]

    response = client.get("/group")
    assert response.status_code == 200
    data = response.json()
    item = next(item for item in data["items"] if item["id"] == group_id)
    assert item["well_count"] == 0

    cleanup_post_test(Group, group_id)


def test_get_group_by_id(group):
    response = client.get(f"/group/{group.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == group.id
    assert data["created_at"] == group.created_at.astimezone(timezone.utc).strftime(
        DT_FMT
    )
    assert data["name"] == group.name
    assert data["project_area"] == to_shape(group.project_area).wkt
    assert data["description"] == group.description
    assert data["parent_group_id"] == group.parent_group_id
    assert data["release_status"] == group.release_status
    assert data["well_count"] == 1


def test_get_group_by_id_404_not_found(group):
    bad_id = 99999
    response = client.get(f"/group/{bad_id}")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"] == f"Group with ID {bad_id} not found."


@pytest.mark.skip("associations not yet implemented")
def test_get_group_things():
    response = client.get("/group/association")
    assert response.status_code == 200
    assert len(response.json()) > 0


# PATCH tests ==================================================================


def test_patch_group(group):
    payload = {"name": "Updated Group", "release_status": "private"}
    response = client.patch(f"/group/{group.id}", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == group.id
    assert data["name"] == payload["name"]
    assert data["release_status"] == payload["release_status"]

    cleanup_patch_test(Group, payload, group)


def test_patch_group_404_not_found(group):
    payload = {"name": "Failed group patch"}
    bad_id = 99999
    response = client.patch(f"/group/{bad_id}", json=payload)
    assert response.status_code == 404
    data = response.json()
    assert data["detail"] == f"Group with ID {bad_id} not found."


# DELETE tests =================================================================


def test_delete_group(second_group):
    response = client.delete(f"/group/{second_group.id}")
    assert response.status_code == 204

    # verify deletion
    response = client.get(f"/group/{second_group.id}")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"] == f"Group with ID {second_group.id} not found."


def test_delete_group_404_not_found(second_group):
    bad_id = 99999
    response = client.delete(f"/group/{bad_id}")
    assert response.status_code == 404
    data = response.json()
    assert data["detail"] == f"Group with ID {bad_id} not found."


# GROUP-THING association tests ================================================


def test_add_thing_to_group_route(spring_thing):
    payload = {
        "release_status": "private",
        "name": "Association Test Group",
        "description": "Temporary group for association test.",
    }
    create_response = client.post("/group", json=payload)
    assert create_response.status_code == 201
    group_id = create_response.json()["id"]

    response = client.post(f"/group/{group_id}/things/{spring_thing.id}")
    assert response.status_code == 201
    data = response.json()
    assert data["group_id"] == group_id
    assert data["thing_id"] == spring_thing.id
    assert data["created_by_id"] == "1234567890"
    assert data["created_by_name"] == "foobar"

    cleanup_post_test(GroupThingAssociation, data["id"])
    cleanup_post_test(Group, group_id)


def test_add_thing_to_group_route_409_duplicate(group, water_well_thing):
    response = client.post(f"/group/{group.id}/things/{water_well_thing.id}")
    assert response.status_code == 409


def test_remove_thing_from_group_route(group, water_well_thing):
    response = client.delete(f"/group/{group.id}/things/{water_well_thing.id}")
    assert response.status_code == 204

    # restore association for other tests using this fixture
    with session_ctx() as session:
        session.add(
            GroupThingAssociation(group_id=group.id, thing_id=water_well_thing.id)
        )
        session.commit()


def test_add_thing_to_group_notifies_slack(spring_thing, monkeypatch):
    calls: list[tuple[str, dict]] = []

    def _capture(webhook_url: str, payload: dict) -> None:
        calls.append((webhook_url, payload))

    monkeypatch.setenv("SLACK_EDITS_WEBHOOK_URL", "https://hooks.slack.test/edit")
    monkeypatch.setattr(
        "services.edit_notification_helper._post_slack_async",
        _capture,
    )

    payload = {
        "release_status": "private",
        "name": "Slack Association Group",
        "description": "Temporary group for Slack test.",
    }
    create_response = client.post("/group", json=payload)
    group_id = create_response.json()["id"]

    response = client.post(f"/group/{group_id}/things/{spring_thing.id}")
    assert response.status_code == 201
    assoc_id = response.json()["id"]

    project_calls = [call for call in calls if "Project added" in call[1]["text"]]
    assert len(project_calls) == 1
    assert spring_thing.name in project_calls[0][1]["text"]

    cleanup_post_test(GroupThingAssociation, assoc_id)
    cleanup_post_test(Group, group_id)


def test_remove_thing_from_group_notifies_slack(group, water_well_thing, monkeypatch):
    calls: list[tuple[str, dict]] = []

    def _capture(webhook_url: str, payload: dict) -> None:
        calls.append((webhook_url, payload))

    monkeypatch.setenv("SLACK_EDITS_WEBHOOK_URL", "https://hooks.slack.test/edit")
    monkeypatch.setattr(
        "services.edit_notification_helper._post_slack_async",
        _capture,
    )

    response = client.delete(f"/group/{group.id}/things/{water_well_thing.id}")
    assert response.status_code == 204
    assert len(calls) == 1
    assert water_well_thing.name in calls[0][1]["text"]

    with session_ctx() as session:
        session.add(
            GroupThingAssociation(group_id=group.id, thing_id=water_well_thing.id)
        )
        session.commit()
