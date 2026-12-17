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
import importlib
from contextlib import contextmanager

import pytest
from sqlalchemy import select

from db.engine import session_ctx
from db.group import Group, GroupThingAssociation
from db.thing import Thing

mig = importlib.import_module(
    "data_migrations.migrations.20261217_0001_merge_production_duplicate_projects"
)

MP = mig.MONITORING_PLAN
GA = mig.GEOGRAPHIC_AREA


@contextmanager
def _tables(merges=(), deletes=()):
    """Swap in tables naming only this test's rows, so nothing real is touched."""
    original = (mig.MERGES, mig.DELETES)
    mig.MERGES, mig.DELETES = tuple(merges), tuple(deletes)
    try:
        yield
    finally:
        mig.MERGES, mig.DELETES = original


def _group(session, name, group_type=MP, parent=None):
    group = Group(name=name, group_type=group_type, parent_group_id=parent)
    session.add(group)
    session.commit()
    session.refresh(group)
    return group


def _things(session, *names):
    things = [
        Thing(name=n, thing_type="water well", release_status="public") for n in names
    ]
    session.add_all(things)
    session.commit()
    for thing in things:
        session.refresh(thing)
    return things


def _link(session, group, *things):
    session.add_all(
        GroupThingAssociation(group_id=group.id, thing_id=t.id) for t in things
    )
    session.commit()


def _ref(group, wells=None):
    return mig.GroupRef(group.name, group.group_type, group.id, wells)


def _members(session, group_id):
    return set(
        session.scalars(
            select(GroupThingAssociation.thing_id).where(
                GroupThingAssociation.group_id == group_id
            )
        ).all()
    )


def _cleanup(session, groups=(), things=()):
    session.rollback()
    for obj in [*groups, *things]:
        existing = session.get(type(obj), obj.id)
        if existing is not None:
            session.delete(existing)
    session.commit()


def test_merges_wells_into_survivor_and_deletes_folded_rows():
    with session_ctx() as session:
        survivor = _group(session, "Dup Survivor")
        same = _group(session, "Dup Same")
        subset = _group(session, "Dup Subset")
        area = _group(session, "Dup Area", GA)
        a, b, c = _things(session, "Dup Well A", "Dup Well B", "Dup Well C")
        _link(session, survivor, c)
        _link(session, same, a, b)
        _link(session, subset, a)
        try:
            merge = mig.Merge(
                survivor=_ref(survivor),
                folded=(_ref(same, 2), _ref(subset, 1), _ref(area, 0)),
            )
            with _tables(merges=[merge]):
                plan = mig.build_plan(session)
                assert [m.wells_linked for m in plan.merges] == [2, 0, 0]
                assert plan.merges[1].wells_already_there == 1
                mig.run(session)

            assert _members(session, survivor.id) == {a.id, b.id, c.id}
            for gone in (same, subset, area):
                assert session.get(Group, gone.id) is None
        finally:
            _cleanup(session, [survivor, same, subset, area], [a, b, c])


def test_deletes_empty_geographic_areas():
    with session_ctx() as session:
        area = _group(session, "Dup Stale Area", GA)
        try:
            with _tables(deletes=[_ref(area, 0)]):
                mig.run(session)
            assert session.get(Group, area.id) is None
        finally:
            _cleanup(session, [area])


def test_names_are_case_sensitive():
    with session_ctx() as session:
        upper = _group(session, "Dup Case Network")
        lower = _group(session, "dup Case Network")
        (well,) = _things(session, "Dup Case Well")
        _link(session, lower, well)
        try:
            merge = mig.Merge(survivor=_ref(upper), folded=(_ref(lower, 1),))
            with _tables(merges=[merge]):
                mig.run(session)
            assert session.get(Group, upper.id) is not None
            assert session.get(Group, lower.id) is None
            assert _members(session, upper.id) == {well.id}
        finally:
            _cleanup(session, [upper, lower], [well])


@pytest.mark.parametrize("drift", ["id", "wells", "children", "no_survivor"])
def test_any_drift_refuses_and_writes_nothing(drift):
    with session_ctx() as session:
        survivor = _group(session, "Drift Survivor")
        folded = _group(session, "Drift Folded")
        area = _group(session, "Drift Area", GA)
        (well,) = _things(session, "Drift Well")
        _link(session, folded, well)
        child = None
        try:
            folded_ref = _ref(folded, 1)
            survivor_ref = _ref(survivor)
            if drift == "id":
                folded_ref = mig.GroupRef(folded.name, MP, folded.id + 1000, 1)
            elif drift == "wells":
                folded_ref = _ref(folded, 5)
            elif drift == "children":
                child = _group(session, "Drift Child", parent=folded.id)
            elif drift == "no_survivor":
                survivor_ref = mig.GroupRef("Drift Missing", MP, 999999, None)

            merge = mig.Merge(survivor=survivor_ref, folded=(folded_ref,))
            with _tables(merges=[merge], deletes=[_ref(area, 0)]):
                assert mig.dry_run(session).drift
                with pytest.raises(mig.DuplicateProjectDrift):
                    mig.run(session)

            session.rollback()
            # The area is valid on its own, but all or nothing keeps it.
            assert session.get(Group, area.id) is not None
            assert session.get(Group, folded.id) is not None
            assert _members(session, survivor.id) == set()
        finally:
            _cleanup(session, [g for g in (child, survivor, folded, area) if g], [well])


def test_delete_with_wells_is_drift():
    with session_ctx() as session:
        area = _group(session, "Drift Area With Wells", GA)
        (well,) = _things(session, "Drift Area Well")
        _link(session, area, well)
        try:
            with _tables(deletes=[_ref(area, 0)]):
                with pytest.raises(mig.DuplicateProjectDrift):
                    mig.run(session)
            session.rollback()
            assert session.get(Group, area.id) is not None
        finally:
            _cleanup(session, [area], [well])


def test_absent_rows_are_a_no_op_and_rerun_is_idempotent():
    with session_ctx() as session:
        survivor = _group(session, "Rerun Survivor")
        folded = _group(session, "Rerun Folded")
        area = _group(session, "Rerun Area", GA)
        try:
            merge = mig.Merge(survivor=_ref(survivor), folded=(_ref(folded, 0),))
            with _tables(merges=[merge], deletes=[_ref(area, 0)]):
                mig.run(session)
                plan = mig.dry_run(session)
                assert not plan.merges and not plan.deletes and not plan.drift
                assert len(plan.absent) == 2
                mig.run(session)
            assert session.get(Group, survivor.id) is not None
        finally:
            _cleanup(session, [survivor, folded, area])


def test_real_tables_are_a_no_op_on_a_database_without_those_rows():
    """Staging and a fresh test database hold none of production's rows."""
    with session_ctx() as session:
        plan = mig.build_plan(session)
        assert not plan.merges and not plan.deletes and not plan.drift


def test_real_tables_are_internally_consistent():
    refs = [m.survivor for m in mig.MERGES]
    refs += [f for m in mig.MERGES for f in m.folded] + list(mig.DELETES)
    keys = [(r.name, r.group_type) for r in refs]
    assert len(keys) == len(set(keys))
    ids = [r.expected_id for r in refs]
    assert len(ids) == len(set(ids))
    assert all(r.expected_wells == 0 for r in mig.DELETES)
    assert all(m.survivor.expected_wells is None for m in mig.MERGES)
    assert all(f.expected_wells is not None for m in mig.MERGES for f in m.folded)
    assert len(refs) - len(mig.MERGES) == 22  # 7 folded + 15 deleted
