# ===============================================================================
# Copyright 2026 ross
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ===============================================================================
"""
The hydrograph corrector's publish and range-delete endpoints, and the
per-reading read, edit, and delete routes on the same path.

Writes are gated on `AMP.Admin`, reads on the AMP viewer tier. These tests
override both dependencies, so they cover the behaviour, not the grant.
"""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, select, text

from core.dependencies import amp_admin_function, amp_viewer_function
from db import Deployment, Sensor, Thing, TransducerObservation
from db.engine import engine, session_ctx
from db.transducer import TransducerObservationBlock
from main import app
from tests import client, get_parameter_id, override_authentication

PUBLISH_URL = "/observation/transducer-groundwater-level/block"
READ_URL = "/observation/transducer-groundwater-level"

T0 = datetime(2025, 1, 15, tzinfo=timezone.utc)


def _groundwater_level_parameter_id() -> int:
    return get_parameter_id("groundwater level", "Field Parameter")


@pytest.fixture(scope="module", autouse=True)
def override_authentication_dependency_fixture():
    app.dependency_overrides[amp_admin_function] = override_authentication(
        default={"name": "foobar", "sub": "1234567890"}
    )
    app.dependency_overrides[amp_viewer_function] = override_authentication()

    yield

    app.dependency_overrides = {}


@pytest.fixture()
def published_well():
    """A well with one deployment and nothing stored yet."""
    with session_ctx() as session:
        thing = Thing(
            name=f"Hydrograph Publish Well {datetime.now().timestamp()}",
            first_visit_date="2023-03-03",
            thing_type="water well",
            release_status="draft",
            well_depth=200,
            hole_depth=200,
            well_casing_diameter=5.0,
            well_casing_depth=200.0,
        )
        sensor = Sensor(
            name=f"Hydrograph Publish Sensor {datetime.now().timestamp()}",
            sensor_type="Pressure Transducer",
            model="Model X",
            serial_no=f"serial-{datetime.now().timestamp()}",
            pcn_number=f"pcn-{datetime.now().timestamp()}",
            owner_agency="NMBGMR",
            sensor_status="In Service",
            release_status="draft",
        )
        session.add_all([thing, sensor])
        session.flush()

        deployment = Deployment(
            sensor_id=sensor.id,
            thing_id=thing.id,
            installation_date="2020-01-01",
            removal_date=None,
            recording_interval=6,
            recording_interval_units="hour",
        )
        session.add(deployment)
        session.commit()

        thing_id, deployment_id, sensor_id = thing.id, deployment.id, sensor.id

    yield thing_id, deployment_id

    with session_ctx() as session:
        deployment_ids = session.scalars(
            select(Deployment.id).where(Deployment.thing_id == thing_id)
        ).all()
        if deployment_ids:
            for observation in session.scalars(
                select(TransducerObservation).where(
                    TransducerObservation.deployment_id.in_(deployment_ids)
                )
            ).all():
                session.delete(observation)
        for block in session.scalars(
            select(TransducerObservationBlock).where(
                TransducerObservationBlock.thing_id == thing_id
            )
        ).all():
            session.delete(block)
        session.flush()
        for model, pk in ((Deployment, deployment_id), (Thing, thing_id)):
            obj = session.get(model, pk)
            if obj is not None:
                session.delete(obj)
        session.flush()
        sensor = session.get(Sensor, sensor_id)
        if sensor is not None:
            session.delete(sensor)
        session.commit()


def _payload(thing_id, hours=(0, 6, 12), **overrides):
    payload = {
        "thing_id": thing_id,
        "parameter_id": _groundwater_level_parameter_id(),
        "release_status": "provisional",
        "review_status": "not reviewed",
        "provenance": {
            "source_file": "SO-0167_20250115.csv",
            "source_kind": "water_head",
            "corrections": ["convert_water_head (drift corrected)"],
            "notes": "Snapped to 2025-01-15 manual measurement.",
        },
        "measurements": [
            {
                "observation_datetime": (T0 + timedelta(hours=h)).isoformat(),
                "value": 42.5 + index * 0.01,
            }
            for index, h in enumerate(hours)
        ],
    }
    payload.update(overrides)
    return payload


# --------------------------------------------------------------------------
# publish
# --------------------------------------------------------------------------
def test_publish_creates_one_block_and_all_of_its_readings(published_well):
    thing_id, deployment_id = published_well

    response = client.post(PUBLISH_URL, json=_payload(thing_id))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["observation_count"] == 3
    assert body["thing_id"] == thing_id
    # Deployment resolved server-side: the payload never named one.
    assert body["deployment_id"] == deployment_id

    block = body["block"]
    assert block["release_status"] == "provisional"
    assert block["review_status"] == "not reviewed"
    assert block["source_file"] == "SO-0167_20250115.csv"
    assert block["corrections"] == ["convert_water_head (drift corrected)"]
    assert block["comment"] == "Snapped to 2025-01-15 manual measurement."

    # Span is derived from the data, not sent by the client.
    assert block["start_datetime"] == "2025-01-15T00:00:00Z"
    assert block["end_datetime"] == "2025-01-15T12:00:00Z"


def test_publish_batches_its_readings_rather_than_one_round_trip_each(
    published_well,
):
    """
    BDMS-1445: a plain executemany goes to pg8000 one row per round trip, so
    publish time grew with the row count -- noticeable at a few hundred
    readings and past the request timeout at ~47k. The readings have to reach
    the database as a few multi-row INSERT statements.

    Asserts the statement shape rather than a duration, which would be flaky
    and, against a database a millisecond away, would not show the problem.
    """
    thing_id, _ = published_well
    count = 2500
    rows_per_statement = []

    def record(conn, cursor, statement, parameters, context, executemany):
        # The space and bracket keep the block table's INSERT out of this.
        if (
            statement.lstrip()
            .upper()
            .startswith("INSERT INTO TRANSDUCER_OBSERVATION (")
        ):
            # One "(%s" per VALUES tuple. An executemany would have one tuple
            # and its rows in `parameters`, which is the round-trip-per-row case.
            rows_per_statement.append(statement.count("(%s"))

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.post(PUBLISH_URL, json=_payload(thing_id, hours=range(count)))
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert response.status_code == 201, response.text
    assert response.json()["observation_count"] == count
    assert sum(rows_per_statement) == count, rows_per_statement
    # Hundreds of rows to a statement; the exact page size is SQLAlchemy's.
    assert len(rows_per_statement) <= count // 100, rows_per_statement


def test_published_readings_come_back_from_the_read_endpoint(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))

    response = client.get(READ_URL, params={"thing_id": thing_id})

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 3
    # Newest first by default, so a client can ask for the latest with size 1.
    assert items[0]["observation"]["observation_datetime"] == "2025-01-15T12:00:00Z"
    # Unreviewed on publish is provisional on USGS terms.
    assert items[0]["observation"]["data_maturity"] == "provisional"


def test_per_reading_notes_are_persisted(published_well):
    thing_id, _ = published_well
    payload = _payload(thing_id)
    payload["measurements"][1]["note"] = "spurious reflection removed"

    client.post(PUBLISH_URL, json=payload)

    response = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"})
    observations = [item["observation"] for item in response.json()["items"]]
    assert observations[0]["note"] is None
    assert observations[1]["note"] == "spurious reflection removed"


def test_a_single_reading_publishes_as_a_zero_width_block(published_well):
    thing_id, _ = published_well

    response = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0,)))

    assert response.status_code == 201, response.text
    block = response.json()["block"]
    assert block["start_datetime"] == block["end_datetime"]


def test_overlapping_publish_is_rejected_and_names_the_blocks(published_well):
    thing_id, _ = published_well
    first = client.post(PUBLISH_URL, json=_payload(thing_id))
    first_block_id = first.json()["block"]["id"]

    response = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(6, 18)))

    assert response.status_code == 409
    detail = response.json()["detail"][0]
    assert str(first_block_id) in detail["msg"]
    assert detail["input"]["overlapping_blocks"][0]["id"] == first_block_id


def _replace(thing_id, hours):
    return client.post(
        PUBLISH_URL,
        params={"replace_overlapping": "true"},
        json=_payload(thing_id, hours=hours),
    )


def _stored(thing_id):
    """Every stored reading on the well as {hour offset: value}."""
    items = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"}).json()[
        "items"
    ]
    readings = [item["observation"] for item in items]
    return {
        (datetime.fromisoformat(reading["observation_datetime"]) - T0).total_seconds()
        / 3600: reading["value"]
        for reading in readings
    }


def _block_span(block_id):
    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, block_id)
        if block is None:
            return None
        return block.start_datetime, block.end_datetime


def _at(hours):
    return T0 + timedelta(hours=hours)


def test_replacing_the_end_of_a_block_keeps_the_readings_before_it(
    published_well,
):
    # BDMS-1541: replace used to delete the whole overlapping block, so every
    # reading outside the corrected stretch was lost.
    thing_id, _ = published_well
    old_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]

    response = _replace(thing_id, hours=(6, 18))

    assert response.status_code == 201, response.text
    new_block = response.json()["block"]
    assert new_block["id"] != old_id
    assert _block_span(old_id) == (_at(0), _at(0))
    # The reading before the span survives with its original value; the ones
    # inside it carry the replacement's.
    assert _stored(thing_id) == {0: 42.5, 6: 42.5, 18: 42.51}


def test_replacing_the_start_of_a_block_keeps_the_readings_after_it(
    published_well,
):
    thing_id, _ = published_well
    old_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(6, 12, 18))
    ).json()["block"]["id"]

    response = _replace(thing_id, hours=(0, 6))

    assert response.status_code == 201, response.text
    assert _block_span(old_id) == (_at(12), _at(18))
    assert _stored(thing_id) == {0: 42.5, 6: 42.51, 12: 42.51, 18: 42.52}


def test_replacing_a_span_covering_the_whole_block_removes_it(published_well):
    thing_id, _ = published_well
    old_id = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(6, 12))).json()[
        "block"
    ]["id"]

    response = _replace(thing_id, hours=(0, 6, 12, 18))

    assert response.status_code == 201, response.text
    assert _block_span(old_id) is None
    assert _stored(thing_id) == {0: 42.5, 6: 42.51, 12: 42.52, 18: 42.53}


def test_replacing_across_two_blocks_narrows_both(published_well):
    thing_id, _ = published_well
    first_id = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0, 6))).json()[
        "block"
    ]["id"]
    second_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(12, 18))
    ).json()["block"]["id"]

    response = _replace(thing_id, hours=(6, 12))

    assert response.status_code == 201, response.text
    assert _block_span(first_id) == (_at(0), _at(0))
    assert _block_span(second_id) == (_at(18), _at(18))
    assert _stored(thing_id) == {0: 42.5, 6: 42.5, 12: 42.51, 18: 42.51}


def _blocks(thing_id):
    with session_ctx() as session:
        return session.scalars(
            select(TransducerObservationBlock)
            .where(TransducerObservationBlock.thing_id == thing_id)
            .order_by(TransducerObservationBlock.start_datetime)
        ).all()


def test_replacing_inside_a_block_splits_it_around_the_new_series(
    published_well,
):
    # The BDMS-1541 retest: a corrected Dec-Jun stretch re-uploaded inside a
    # block spanning years. Both sides of the old block have to survive.
    thing_id, _ = published_well
    old_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(0, 6, 12, 18, 24))
    ).json()["block"]["id"]

    response = _replace(thing_id, hours=(9, 15))

    assert response.status_code == 201, response.text
    new_id = response.json()["block"]["id"]
    assert _stored(thing_id) == {
        0: 42.5,
        6: 42.51,
        9: 42.5,
        15: 42.51,
        18: 42.53,
        24: 42.54,
    }

    blocks = _blocks(thing_id)
    assert [(b.start_datetime, b.end_datetime) for b in blocks] == [
        (_at(0), _at(6)),
        (_at(9), _at(15)),
        (_at(18), _at(24)),
    ]
    head, new, tail = blocks
    assert head.id == old_id
    assert new.id == new_id
    # The part after the new series is the same published data, so it reads
    # as the original did.
    for field in (
        "review_status",
        "release_status",
        "source_file",
        "source_kind",
        "corrections",
        "comment",
        "created_by_id",
        "created_by_name",
    ):
        assert getattr(tail, field) == getattr(head, field), field


def test_a_split_replaces_readings_on_the_series_bounds(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0, 6, 12, 18, 24)))

    response = _replace(thing_id, hours=(6, 18))

    assert response.status_code == 201, response.text
    assert [(b.start_datetime, b.end_datetime) for b in _blocks(thing_id)] == [
        (_at(0), _at(0)),
        (_at(6), _at(18)),
        (_at(24), _at(24)),
    ]
    assert _stored(thing_id) == {0: 42.5, 6: 42.5, 18: 42.51, 24: 42.54}


def test_a_split_block_wider_than_its_readings_fits_each_part_to_them(
    published_well,
):
    # Older blocks can claim a span wider than the readings they hold. Each
    # part is fitted to its own readings, not to the old block's bounds.
    thing_id, _ = published_well
    old_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(6, 12, 18))
    ).json()["block"]["id"]
    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, old_id)
        block.start_datetime, block.end_datetime = _at(-48), _at(48)
        session.commit()

    response = _replace(thing_id, hours=(10, 14))

    assert response.status_code == 201, response.text
    assert [(b.start_datetime, b.end_datetime) for b in _blocks(thing_id)] == [
        (_at(6), _at(6)),
        (_at(10), _at(14)),
        (_at(18), _at(18)),
    ]


def _overlapping_legacy_blocks(thing_id, first_status, second_status):
    """
    Two overlapping blocks, as the legacy transfer writes them: the first
    claims [0, 24] but holds only the readings at 0 and 3; the second starts
    later, at 6, so the reader shows everything from 6 on under it.
    """
    first_id = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0, 3))).json()[
        "block"
    ]["id"]
    second_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(6, 12, 18, 24))
    ).json()["block"]["id"]
    with session_ctx() as session:
        first = session.get(TransducerObservationBlock, first_id)
        first.end_datetime = _at(24)
        first.review_status = first_status
        session.get(TransducerObservationBlock, second_id).review_status = second_status
        session.commit()
    return first_id, second_id


def _shown_status(thing_id):
    """{hour offset: review status of the block the reader shows it under}."""
    items = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"}).json()[
        "items"
    ]
    return {
        (
            datetime.fromisoformat(item["observation"]["observation_datetime"]) - T0
        ).total_seconds()
        / 3600: item["block"]["review_status"]
        for item in items
    }


def test_splitting_overlapping_blocks_does_not_give_both_the_same_tail(
    published_well,
):
    # Fitted to every reading in its span, the first block's tail would be
    # [18, 24] -- the same as the second's -- and with matching statuses the
    # unique constraint would roll the whole overwrite back.
    thing_id, _ = published_well
    first_id, second_id = _overlapping_legacy_blocks(
        thing_id, "not reviewed", "not reviewed"
    )

    response = _replace(thing_id, hours=(9, 15))

    assert response.status_code == 201, response.text
    assert [(b.start_datetime, b.end_datetime) for b in _blocks(thing_id)] == [
        (_at(0), _at(3)),
        (_at(6), _at(6)),
        (_at(9), _at(15)),
        (_at(18), _at(24)),
    ]
    assert _block_span(first_id) == (_at(0), _at(3))
    assert _block_span(second_id) == (_at(6), _at(6))


def test_splitting_overlapping_blocks_keeps_what_the_reader_shows(published_well):
    thing_id, _ = published_well
    _overlapping_legacy_blocks(thing_id, "approved", "not reviewed")
    before = _shown_status(thing_id)
    assert before == {
        0: "approved",
        3: "approved",
        6: "not reviewed",
        12: "not reviewed",
        18: "not reviewed",
        24: "not reviewed",
    }

    response = _replace(thing_id, hours=(9, 15))

    assert response.status_code == 201, response.text
    after = _shown_status(thing_id)
    # Unchanged readings read exactly as before; only the replaced span moved.
    assert {h: after[h] for h in (0, 3, 6, 18, 24)} == {
        h: before[h] for h in (0, 3, 6, 18, 24)
    }


def test_the_tail_of_a_split_reviewed_block_keeps_its_reviewer(published_well):
    thing_id, _ = published_well
    old_id = client.post(
        PUBLISH_URL, json=_payload(thing_id, hours=(0, 6, 12, 18, 24))
    ).json()["block"]["id"]
    review = client.patch(_review_url(old_id), json={"review_status": "approved"})
    assert review.status_code == 200, review.text

    response = _replace(thing_id, hours=(9, 15))

    assert response.status_code == 201, response.text
    head, _, tail = _blocks(thing_id)
    assert head.id == old_id
    assert tail.review_status == "approved"
    assert tail.review_state == "approved"
    assert (tail.updated_by_id, tail.updated_by_name) == (
        head.updated_by_id,
        head.updated_by_name,
    )
    assert tail.updated_by_name == "foobar"


def test_publish_is_atomic_when_a_reading_collides(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))

    # Delete the block but leave its readings, which is what a hand-deleted
    # block leaves behind: rows the reader ignores but storage still holds.
    with session_ctx() as session:
        for block in session.scalars(
            select(TransducerObservationBlock).where(
                TransducerObservationBlock.thing_id == thing_id
            )
        ).all():
            session.delete(block)
        session.commit()

    response = client.post(PUBLISH_URL, json=_payload(thing_id))

    assert response.status_code == 409
    assert "no block covers" in response.json()["detail"][0]["msg"]

    with session_ctx() as session:
        blocks = session.scalars(
            select(TransducerObservationBlock).where(
                TransducerObservationBlock.thing_id == thing_id
            )
        ).all()
        assert blocks == []


def test_unknown_thing_is_a_404(published_well):
    response = client.post(PUBLISH_URL, json=_payload(-1))
    assert response.status_code == 404


def test_out_of_order_measurements_point_at_the_offending_row(published_well):
    thing_id, _ = published_well
    payload = _payload(thing_id, hours=(0, 12, 6))

    response = client.post(PUBLISH_URL, json=payload)

    assert response.status_code == 422
    assert any(
        error["loc"][:3] == ["body", "measurements"]
        for error in response.json()["detail"]
    )


def test_naive_timestamps_are_rejected(published_well):
    thing_id, _ = published_well
    payload = _payload(thing_id)
    payload["measurements"][0]["observation_datetime"] = "2025-01-15T00:00:00"

    response = client.post(PUBLISH_URL, json=payload)

    assert response.status_code == 422


def test_an_empty_series_is_rejected(published_well):
    thing_id, _ = published_well
    response = client.post(PUBLISH_URL, json=_payload(thing_id, hours=()))
    assert response.status_code == 422


def test_a_deployment_on_another_well_is_rejected(published_well, sensor):
    thing_id, _ = published_well
    with session_ctx() as session:
        other = Thing(
            name=f"Hydrograph Other Well {datetime.now().timestamp()}",
            first_visit_date="2023-03-03",
            thing_type="water well",
            release_status="draft",
        )
        session.add(other)
        session.flush()
        other_deployment = Deployment(
            sensor_id=sensor.id, thing_id=other.id, installation_date="2020-01-01"
        )
        session.add(other_deployment)
        session.commit()
        other_deployment_id, other_thing_id = other_deployment.id, other.id

    try:
        response = client.post(
            PUBLISH_URL,
            json=_payload(thing_id, deployment_id=other_deployment_id),
        )
        assert response.status_code == 422
        assert "belongs to thing" in response.json()["detail"][0]["msg"]
    finally:
        with session_ctx() as session:
            session.delete(session.get(Deployment, other_deployment_id))
            session.flush()
            session.delete(session.get(Thing, other_thing_id))
            session.commit()


# --------------------------------------------------------------------------
# range delete
# --------------------------------------------------------------------------
def test_deleting_the_whole_span_removes_the_block_too(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]

    response = client.request(
        "DELETE",
        READ_URL,
        params={
            "thing_id": thing_id,
            "start_time": T0.isoformat(),
            "end_time": (T0 + timedelta(hours=12)).isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_observation_count"] == 3
    assert body["deleted_block_ids"] == [block_id]
    assert body["updated_block_ids"] == []
    assert client.get(READ_URL, params={"thing_id": thing_id}).json()["items"] == []


def test_a_partial_delete_narrows_the_block_to_the_survivors(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]

    response = client.request(
        "DELETE",
        READ_URL,
        params={
            "thing_id": thing_id,
            "start_time": (T0 + timedelta(hours=6)).isoformat(),
            "end_time": (T0 + timedelta(hours=12)).isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_observation_count"] == 2
    assert body["deleted_block_ids"] == []
    assert body["updated_block_ids"] == [block_id]

    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, block_id)
        assert block.start_datetime == T0
        assert block.end_datetime == T0

    # The survivor is still readable, which it would not be if the narrowed
    # block no longer covered it.
    items = client.get(READ_URL, params={"thing_id": thing_id}).json()["items"]
    assert len(items) == 1


def test_an_inverted_delete_range_is_rejected(published_well):
    thing_id, _ = published_well

    response = client.request(
        "DELETE",
        READ_URL,
        params={
            "thing_id": thing_id,
            "start_time": (T0 + timedelta(hours=12)).isoformat(),
            "end_time": T0.isoformat(),
        },
    )

    assert response.status_code == 422


def test_delete_without_a_bound_is_rejected(published_well):
    thing_id, _ = published_well

    response = client.request("DELETE", READ_URL, params={"thing_id": thing_id})

    assert response.status_code == 422


def test_delete_for_an_unknown_well_is_a_404():
    response = client.request(
        "DELETE",
        READ_URL,
        params={
            "thing_id": -1,
            "start_time": T0.isoformat(),
            "end_time": (T0 + timedelta(hours=12)).isoformat(),
        },
    )

    assert response.status_code == 404


# --------------------------------------------------------------------------
# read ordering
# --------------------------------------------------------------------------
def test_ascending_order_is_honoured(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))

    items = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"}).json()[
        "items"
    ]

    assert items[0]["observation"]["observation_datetime"] == "2025-01-15T00:00:00Z"


def test_an_unknown_sort_field_is_rejected_rather_than_ignored(published_well):
    thing_id, _ = published_well

    response = client.get(READ_URL, params={"thing_id": thing_id, "sort": "nonsense"})

    assert response.status_code == 422


def test_an_unknown_order_is_rejected_rather_than_silently_descending(published_well):
    # `ascending` is the obvious near-miss for `asc`, and it used to return 200
    # with the rows in exactly the opposite order to the one asked for.
    thing_id, _ = published_well

    response = client.get(READ_URL, params={"thing_id": thing_id, "order": "ascending"})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", "order"]


# --------------------------------------------------------------------------
# deployment resolution at the service boundary
#
# domain.hydrograph covers the rule itself; these cover the translation of its
# verdicts into responses, and the path where the client names a deployment
# and the rule never runs.
# --------------------------------------------------------------------------
def test_an_explicitly_named_deployment_is_used_as_given(published_well):
    thing_id, deployment_id = published_well

    response = client.post(
        PUBLISH_URL, json=_payload(thing_id, deployment_id=deployment_id)
    )

    assert response.status_code == 201, response.text
    assert response.json()["deployment_id"] == deployment_id


def test_unknown_deployment_is_a_404(published_well):
    thing_id, _ = published_well

    response = client.post(PUBLISH_URL, json=_payload(thing_id, deployment_id=-1))

    assert response.status_code == 404
    assert response.json()["detail"][0]["loc"] == ["body", "deployment_id"]


def test_a_parameter_this_route_does_not_serve_is_rejected(published_well):
    # A block published under another parameter would be invisible to the read
    # and delete routes on this path, which resolve groundwater level
    # themselves -- a 201 for data that could then never be listed or removed
    # here.
    thing_id, _ = published_well
    other_parameter_id = get_parameter_id("pH", "Field Parameter")

    response = client.post(
        PUBLISH_URL, json=_payload(thing_id, parameter_id=other_parameter_id)
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "parameter_id"]


def test_an_unknown_parameter_is_rejected_too(published_well):
    thing_id, _ = published_well

    response = client.post(PUBLISH_URL, json=_payload(thing_id, parameter_id=-1))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "parameter_id"]


def test_two_covering_deployments_are_a_422_not_a_coin_flip(published_well, sensor):
    thing_id, _ = published_well
    with session_ctx() as session:
        second = Deployment(
            sensor_id=sensor.id,
            thing_id=thing_id,
            installation_date="2019-01-01",
            removal_date=None,
        )
        session.add(second)
        session.commit()
        second_id = second.id

    try:
        response = client.post(PUBLISH_URL, json=_payload(thing_id))

        assert response.status_code == 422
        detail = response.json()["detail"][0]
        assert detail["loc"] == ["body", "deployment_id"]
        assert "2 deployments cover" in detail["msg"]
    finally:
        with session_ctx() as session:
            session.delete(session.get(Deployment, second_id))
            session.commit()


def test_a_span_no_deployment_covers_is_a_422(published_well):
    thing_id, deployment_id = published_well
    # Retire the well's only deployment before the series was recorded.
    with session_ctx() as session:
        session.get(Deployment, deployment_id).removal_date = "2021-01-01"
        session.commit()

    try:
        response = client.post(PUBLISH_URL, json=_payload(thing_id))

        assert response.status_code == 422
        assert "No deployment covers" in response.json()["detail"][0]["msg"]
    finally:
        with session_ctx() as session:
            session.get(Deployment, deployment_id).removal_date = None
            session.commit()


def test_deleting_from_a_well_with_no_deployments_removes_nothing():
    with session_ctx() as session:
        thing = Thing(
            name=f"Hydrograph Bare Well {datetime.now().timestamp()}",
            first_visit_date="2023-03-03",
            thing_type="water well",
            release_status="draft",
        )
        session.add(thing)
        session.commit()
        thing_id = thing.id

    try:
        response = client.request(
            "DELETE",
            READ_URL,
            params={
                "thing_id": thing_id,
                "start_time": T0.isoformat(),
                "end_time": (T0 + timedelta(hours=12)).isoformat(),
            },
        )

        assert response.status_code == 200, response.text
        assert response.json() == {
            "deleted_observation_count": 0,
            "deleted_block_ids": [],
            "updated_block_ids": [],
            "thing_id": thing_id,
        }
    finally:
        with session_ctx() as session:
            session.delete(session.get(Thing, thing_id))
            session.commit()


def test_audit_stamping_survives_a_non_dict_user():
    # `authenticated()` yields the token claims, but the development bypass
    # yields `True`. Reachable in any environment running with
    # AUTHENTIK_DISABLE_AUTHENTICATION, where a publish must still write rather
    # than fail reaching into a bool for a subject id.
    from services.transducer_helper import _created_by

    assert _created_by(True) == (None, None)
    assert _created_by({"sub": "1234567890", "name": "foobar"}) == (
        "1234567890",
        "foobar",
    )


def test_a_review_status_outside_the_lexicon_is_rejected(published_well):
    # `review_status` is lexicon-backed, so an unknown term would otherwise
    # reach the column and fail on a foreign key rather than as a bad request.
    thing_id, _ = published_well

    response = client.post(
        PUBLISH_URL, json=_payload(thing_id, review_status="mostly reviewed")
    )

    assert response.status_code == 422
    assert any(
        error["loc"][:2] == ["body", "review_status"]
        for error in response.json()["detail"]
    )


def test_publish_waits_for_a_concurrent_writer_on_the_same_series(published_well):
    """
    The overlap check reads state and then writes based on it, so it is only
    correct if no other writer can slip between the two. Hold the series lock
    from another connection and the publish must block rather than proceed on a
    snapshot that is already stale.
    """
    thing_id, _ = published_well
    parameter_id = _groundwater_level_parameter_id()
    result = {}

    def publish():
        result["response"] = client.post(PUBLISH_URL, json=_payload(thing_id))

    blocker = engine.connect()
    try:
        blocker.execute(
            text("SELECT pg_advisory_xact_lock(:thing_id, :parameter_id)"),
            {"thing_id": thing_id, "parameter_id": parameter_id},
        )

        worker = threading.Thread(target=publish, daemon=True)
        worker.start()
        worker.join(timeout=3)
        assert worker.is_alive(), "publish did not wait for the series lock"

        # Releasing the transaction releases the lock.
        blocker.rollback()

        worker.join(timeout=30)
        assert not worker.is_alive(), "publish never completed after the lock lifted"
    finally:
        blocker.close()

    assert result["response"].status_code == 201, result["response"].text


# --------------------------------------------------------------------------
# single reading: read, edit, delete
# --------------------------------------------------------------------------
def _reading_url(observation_id) -> str:
    return f"{READ_URL}/{observation_id}"


def _reading_ids(thing_id) -> list[int]:
    """Stored reading ids for the well, oldest first."""
    items = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"}).json()[
        "items"
    ]
    return [item["observation"]["id"] for item in items]


def test_a_reading_comes_back_with_its_block_and_well(published_well):
    thing_id, deployment_id = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]
    first = _reading_ids(thing_id)[0]

    response = client.get(_reading_url(first))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["observation"]["id"] == first
    assert body["observation"]["deployment_id"] == deployment_id
    assert body["observation"]["observation_datetime"] == "2025-01-15T00:00:00Z"
    assert body["block"]["id"] == block_id
    assert body["thing_id"] == thing_id


def test_an_unknown_reading_is_a_404():
    response = client.get(_reading_url(987654321))

    assert response.status_code == 404
    assert response.json()["detail"][0]["loc"] == ["path", "observation_id"]


def test_a_reading_no_block_covers_is_reported_not_hidden(published_well):
    """The list skips an orphaned reading; addressed by id, it still exists."""
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]
    first = _reading_ids(thing_id)[0]

    # A block deleted by hand leaves its readings behind.
    with session_ctx() as session:
        session.delete(session.get(TransducerObservationBlock, block_id))
        session.commit()

    response = client.get(_reading_url(first))

    assert response.status_code == 200, response.text
    assert response.json()["block"] is None


def test_editing_a_value_with_a_note_updates_the_reading(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    response = client.patch(
        _reading_url(first),
        json={"value": 40.0, "note": "hand-corrected against tape"},
    )

    assert response.status_code == 200, response.text
    observation = response.json()["observation"]
    assert observation["value"] == 40.0
    assert observation["note"] == "hand-corrected against tape"

    with session_ctx() as session:
        stored = session.get(TransducerObservation, first)
        assert stored.value == 40.0
        assert stored.updated_by_name == "foobar"


def test_editing_a_value_without_a_note_is_rejected(published_well):
    """No note reads as "as measured"; a hand-edited value is not that."""
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    response = client.patch(_reading_url(first), json={"value": 40.0})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "note"]
    with session_ctx() as session:
        assert session.get(TransducerObservation, first).value == 42.5


def test_a_reading_that_already_has_a_note_takes_a_new_value(published_well):
    thing_id, _ = published_well
    payload = _payload(thing_id)
    payload["measurements"][0]["note"] = "spike removed"
    client.post(PUBLISH_URL, json=payload)
    first = _reading_ids(thing_id)[0]

    response = client.patch(_reading_url(first), json={"value": 41.0})

    assert response.status_code == 200, response.text
    assert response.json()["observation"]["note"] == "spike removed"


def test_maturity_and_release_status_can_be_edited(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    response = client.patch(
        _reading_url(first),
        json={"data_maturity": "approved", "release_status": "public"},
    )

    assert response.status_code == 200, response.text
    observation = response.json()["observation"]
    assert observation["data_maturity"] == "approved"
    assert observation["release_status"] == "public"

    # review_state isn't on the response schema yet, so check it at the ORM level.
    with session_ctx() as session:
        updated = session.get(TransducerObservation, first)
        assert updated.review_state == "approved"


@pytest.mark.parametrize(
    "field, value",
    [
        ("observation_datetime", "2025-01-15T01:00:00Z"),
        ("deployment_id", 1),
        ("parameter_id", 1),
    ],
)
def test_fields_that_tie_a_reading_to_its_block_cannot_be_edited(
    published_well, field, value
):
    """Moving a reading in time would orphan it or slide it under another block."""
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    response = client.patch(_reading_url(first), json={field: value})

    assert response.status_code == 422


@pytest.mark.parametrize("field", ["value", "release_status"])
def test_an_explicit_null_on_a_required_field_is_a_422(published_well, field):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    response = client.patch(_reading_url(first), json={field: None})

    assert response.status_code == 422


def test_editing_an_unknown_reading_is_a_404():
    response = client.patch(
        _reading_url(987654321), json={"value": 1.0, "note": "anything"}
    )

    assert response.status_code == 404


def test_deleting_an_interior_reading_leaves_the_block_span_alone(published_well):
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    _, middle, _ = _reading_ids(thing_id)

    response = client.delete(_reading_url(middle))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_observation_count"] == 1
    assert body["deleted_block_ids"] == []
    assert body["updated_block_ids"] == []
    assert body["thing_id"] == thing_id
    assert len(_reading_ids(thing_id)) == 2


def test_deleting_an_end_reading_narrows_the_block(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]
    _, _, last = _reading_ids(thing_id)

    response = client.delete(_reading_url(last))

    assert response.status_code == 200, response.text
    assert response.json()["updated_block_ids"] == [block_id]
    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, block_id)
        assert block.end_datetime == T0 + timedelta(hours=6)


def test_deleting_a_blocks_only_reading_deletes_the_block(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0,))).json()[
        "block"
    ]["id"]
    (only,) = _reading_ids(thing_id)

    response = client.delete(_reading_url(only))

    assert response.status_code == 200, response.text
    assert response.json()["deleted_block_ids"] == [block_id]
    with session_ctx() as session:
        assert session.get(TransducerObservationBlock, block_id) is None


def test_deleting_a_reading_spares_another_sensor_at_the_same_instant(
    published_well, sensor
):
    """
    The case a range delete over one instant gets wrong: it takes every
    deployment's reading on the well at that time.
    """
    thing_id, _ = published_well
    client.post(PUBLISH_URL, json=_payload(thing_id))
    first = _reading_ids(thing_id)[0]

    with session_ctx() as session:
        second = Deployment(
            sensor_id=sensor.id,
            thing_id=thing_id,
            installation_date="2019-01-01",
            removal_date=None,
        )
        session.add(second)
        session.flush()
        neighbour = TransducerObservation(
            parameter_id=_groundwater_level_parameter_id(),
            deployment_id=second.id,
            observation_datetime=T0,
            value=99.0,
            release_status="draft",
        )
        session.add(neighbour)
        session.commit()
        second_id, neighbour_id = second.id, neighbour.id

    try:
        response = client.delete(_reading_url(first))

        assert response.status_code == 200, response.text
        assert response.json()["deleted_observation_count"] == 1
        with session_ctx() as session:
            assert session.get(TransducerObservation, first) is None
            assert session.get(TransducerObservation, neighbour_id) is not None
    finally:
        with session_ctx() as session:
            # Cascades to the neighbouring reading.
            session.delete(session.get(Deployment, second_id))
            session.commit()


def test_deleting_an_unknown_reading_is_a_404():
    response = client.delete(_reading_url(987654321))

    assert response.status_code == 404


# --------------------------------------------------------------------------
# block review
# --------------------------------------------------------------------------
def _review_url(block_id) -> str:
    return f"{PUBLISH_URL}/{block_id}"


def _maturities(thing_id) -> list[str]:
    items = client.get(READ_URL, params={"thing_id": thing_id, "order": "asc"}).json()[
        "items"
    ]
    return [item["observation"]["data_maturity"] for item in items]


def test_approving_a_block_approves_every_reading_it_covers(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]
    assert _maturities(thing_id) == ["provisional"] * 3

    response = client.patch(_review_url(block_id), json={"review_status": "approved"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["block"]["review_status"] == "approved"
    assert body["data_maturity"] == "approved"
    assert body["updated_observation_count"] == 3
    assert _maturities(thing_id) == ["approved"] * 3

    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, block_id)
        assert block.updated_by_name == "foobar"
        assert block.review_state == "approved"

        readings = session.scalars(
            select(TransducerObservation).where(
                TransducerObservation.id.in_(_reading_ids(thing_id))
            )
        ).all()
        assert [r.review_state for r in readings] == ["approved"] * 3


def test_returning_a_block_to_not_reviewed_makes_it_provisional_again(
    published_well,
):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]
    client.patch(_review_url(block_id), json={"review_status": "approved"})

    response = client.patch(
        _review_url(block_id), json={"review_status": "not reviewed"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["data_maturity"] == "provisional"
    assert _maturities(thing_id) == ["provisional"] * 3

    with session_ctx() as session:
        block = session.get(TransducerObservationBlock, block_id)
        assert block.review_state == "provisional"


def test_approving_one_block_leaves_the_next_block_alone(published_well):
    thing_id, _ = published_well
    first = client.post(PUBLISH_URL, json=_payload(thing_id, hours=(0, 6))).json()
    client.post(PUBLISH_URL, json=_payload(thing_id, hours=(12, 18)))

    client.patch(_review_url(first["block"]["id"]), json={"review_status": "approved"})

    assert _maturities(thing_id) == [
        "approved",
        "approved",
        "provisional",
        "provisional",
    ]


def test_an_unknown_review_status_is_rejected(published_well):
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]

    response = client.patch(_review_url(block_id), json={"review_status": "corrected"})

    assert response.status_code == 422
    assert _maturities(thing_id) == ["provisional"] * 3


def test_review_accepts_nothing_but_the_status(published_well):
    """The span is derived from the readings; it is not editable here."""
    thing_id, _ = published_well
    block_id = client.post(PUBLISH_URL, json=_payload(thing_id)).json()["block"]["id"]

    response = client.patch(
        _review_url(block_id),
        json={"review_status": "approved", "start_datetime": T0.isoformat()},
    )

    assert response.status_code == 422


def test_reviewing_an_unknown_block_is_a_404():
    response = client.patch(_review_url(987654321), json={"review_status": "approved"})

    assert response.status_code == 404
    assert response.json()["detail"][0]["loc"] == ["path", "block_id"]
