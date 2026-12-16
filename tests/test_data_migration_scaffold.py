"""Tests for data_migrations/scaffold.py and the runner's safety checks."""

import csv
import importlib
from dataclasses import dataclass

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy_continuum import version_class

from data_migrations import runner
from data_migrations.base import DataMigration
from data_migrations.registry import list_migrations
from data_migrations.scaffold import (
    ID_BATCH_SIZE,
    Plan,
    REPORT_DIR_ENV,
    ReportSpec,
    apply_orm_updates,
    assert_not_versioned,
    batched,
    is_scaffolded,
    is_versioned,
    planned_migration,
    write_change_report,
)
from db.engine import session_ctx
from db.notes import Notes
from db.thing import Thing

# Any revision in the Alembic history works; the test database is at head.
APPLIED_REVISION = "a3b4c5d6e7f8"
TEST_ID_PREFIX = "test_scaffold_"


@dataclass(frozen=True)
class Change:
    name: str
    value: int


SPEC = ReportSpec("scaffold_test", Change)


@pytest.fixture
def report_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(REPORT_DIR_ENV, str(tmp_path))
    return tmp_path


@pytest.fixture
def history_cleanup():
    yield
    with session_ctx() as session:
        runner.ensure_history_table(session)
        session.execute(
            delete(runner.data_migration_history).where(
                runner.data_migration_history.c.id.like(f"{TEST_ID_PREFIX}%")
            )
        )
        session.commit()


def _read_report(path):
    with path.open(newline="") as handle:
        return list(csv.reader(handle))


# ==============================================================================
# batched
# ==============================================================================


def test_batched_splits_at_the_size():
    assert list(batched([1, 2, 3, 4, 5], 2)) == [[1, 2], [3, 4], [5]]
    assert list(batched([1, 2, 3, 4], 2)) == [[1, 2], [3, 4]]
    assert list(batched([], 2)) == []
    assert list(batched(range(ID_BATCH_SIZE + 1)))[-1] == [ID_BATCH_SIZE]


def test_batched_rejects_a_zero_size():
    with pytest.raises(ValueError):
        list(batched([1], 0))


# ==============================================================================
# Change reports
# ==============================================================================


def test_report_columns_come_from_the_row_type(report_dir):
    path = write_change_report(SPEC, [Change("a", 1), Change("b", 2)], mode="run")

    assert path.parent == report_dir
    assert path.name.startswith("scaffold_test_") and path.name.endswith("Z.csv")
    assert _read_report(path) == [["name", "value"], ["a", "1"], ["b", "2"]]


def test_empty_report_still_has_a_header(report_dir):
    path = write_change_report(SPEC, [], mode="dry_run")

    assert _read_report(path) == [["name", "value"]]


def test_mode_column_is_opt_in(report_dir):
    spec = ReportSpec("scaffold_test", Change, include_mode=True)

    path = write_change_report(spec, [Change("a", 1)], mode="dry_run")

    assert _read_report(path) == [["mode", "name", "value"], ["dry_run", "a", "1"]]


def test_report_columns_can_be_overridden(report_dir):
    spec = ReportSpec("scaffold_test", Change, columns=["value"])

    path = write_change_report(spec, [Change("a", 1)], mode="run")

    assert _read_report(path) == [["value"], ["1"]]


def test_back_to_back_reports_never_share_a_file(report_dir):
    first = write_change_report(SPEC, [Change("a", 1)], mode="dry_run")
    second = write_change_report(SPEC, [Change("b", 2)], mode="run")

    assert first != second
    assert len(list(report_dir.glob("scaffold_test_*.csv"))) == 2


def test_report_spec_needs_a_dataclass():
    with pytest.raises(TypeError):
        ReportSpec("x", dict).fieldnames()


# ==============================================================================
# Versioned tables
# ==============================================================================


def test_versioned_models_are_detected():
    assert is_versioned(Thing)
    assert not is_versioned(Notes)
    with pytest.raises(TypeError, match="Continuum-versioned"):
        assert_not_versioned(Thing)
    assert_not_versioned(Notes)


def _make_things(session, *names, status="draft"):
    things = [
        Thing(name=name, thing_type="water well", release_status=status)
        for name in names
    ]
    session.add_all(things)
    session.commit()
    return things


def _delete_things(session, things):
    session.rollback()
    session.execute(delete(Thing).where(Thing.id.in_([t.id for t in things])))
    session.commit()


def _version_count(session, thing_id):
    ThingVersion = version_class(Thing)
    return session.scalar(
        select(func.count())
        .select_from(ThingVersion)
        .where(ThingVersion.id == thing_id)
    )


def test_apply_orm_updates_changes_rows_and_writes_history():
    with session_ctx() as session:
        things = _make_things(session, "Scaffold A", "Scaffold B")
        before = {t.id: _version_count(session, t.id) for t in things}

        changed = apply_orm_updates(
            session,
            Thing,
            {t.id: {"release_status": "public"} for t in things},
            expect={"release_status": "draft"},
            batch_size=1,
        )
        session.commit()

        assert changed == 2
        for thing in things:
            session.refresh(thing)
            assert thing.release_status == "public"
            assert _version_count(session, thing.id) == before[thing.id] + 1

        _delete_things(session, things)


def test_apply_orm_updates_refuses_rows_that_moved_on():
    with session_ctx() as session:
        draft, moved = _make_things(session, "Scaffold Draft", "Scaffold Moved")
        moved.release_status = "private"
        session.commit()

        with pytest.raises(ValueError, match="changed since planning"):
            apply_orm_updates(
                session,
                Thing,
                {t.id: {"release_status": "public"} for t in (draft, moved)},
                expect={"release_status": "draft"},
            )

        session.rollback()
        session.refresh(draft)
        assert draft.release_status == "draft"

        _delete_things(session, [draft, moved])


def test_apply_orm_updates_refuses_missing_rows():
    with session_ctx() as session:
        with pytest.raises(ValueError, match="expected 1 rows"):
            apply_orm_updates(session, Thing, {-1: {"release_status": "public"}})


def test_apply_orm_updates_rejects_unknown_attributes():
    with session_ctx() as session:
        with pytest.raises(AttributeError):
            apply_orm_updates(session, Thing, {1: {"no_such_column": 1}})


def test_apply_orm_updates_with_nothing_to_do():
    with session_ctx() as session:
        assert apply_orm_updates(session, Thing, {}) == 0


# ==============================================================================
# planned_migration
# ==============================================================================


def _fake_migration(rows, calls, *, abort_reason=None, verify=None, report=SPEC):
    def plan(session):
        calls.append("plan")
        return Plan(list(rows), abort_reason=abort_reason)

    def apply(session, plan):
        calls.append("apply")

    return planned_migration(
        id=f"{TEST_ID_PREFIX}planned",
        alembic_revision=APPLIED_REVISION,
        name="scaffold test",
        description="test",
        plan=plan,
        apply=apply,
        report=report,
        verify=verify,
    )


def test_dry_run_returns_the_plan_and_never_applies(report_dir):
    calls = []
    migration = _fake_migration([Change("a", 1)], calls)

    with session_ctx() as session:
        planned = migration.dry_run(session)

    assert [c.name for c in planned] == ["a"]
    assert len(planned) == 1
    assert calls == ["plan"]
    assert len(list(report_dir.glob("scaffold_test_*.csv"))) == 1


def test_run_applies_then_verifies(report_dir):
    calls = []
    migration = _fake_migration(
        [Change("a", 1)], calls, verify=lambda session, plan: calls.append("verify")
    )

    with session_ctx() as session:
        assert migration.run(session) is None

    assert calls == ["plan", "apply", "verify"]


def test_run_with_an_empty_plan_does_not_apply(report_dir):
    calls = []
    migration = _fake_migration([], calls)

    with session_ctx() as session:
        migration.run(session)

    assert calls == ["plan"]


def test_run_aborts_before_applying(report_dir):
    calls = []
    migration = _fake_migration([Change("a", 1)], calls, abort_reason="mismatch")

    with session_ctx() as session:
        with pytest.raises(ValueError, match="mismatch. Nothing was changed; see"):
            migration.run(session)
        # A dry run reports the abort instead of raising.
        migration.dry_run(session)

    assert calls == ["plan", "plan"]


def test_no_report_when_none_is_asked_for(report_dir):
    migration = _fake_migration([Change("a", 1)], [], report=None)

    with session_ctx() as session:
        migration.dry_run(session)

    assert not list(report_dir.iterdir())


# ==============================================================================
# Runner safety checks
# ==============================================================================


def _migration(suffix, run, **kwargs):
    return DataMigration(
        id=f"{TEST_ID_PREFIX}{suffix}",
        alembic_revision=APPLIED_REVISION,
        name=suffix,
        description="test",
        run=run,
        **kwargs,
    )


def _applied_count(session, migration):
    return session.scalar(
        select(func.count())
        .select_from(runner.data_migration_history)
        .where(runner.data_migration_history.c.id == migration.id)
    )


def test_runner_records_a_migration_that_only_flushes(history_cleanup):
    migration = _migration("flushes", lambda session: session.flush())

    with session_ctx() as session:
        assert runner.run_migration(session, migration) is True
        assert _applied_count(session, migration) == 1


def test_runner_refuses_a_commit_inside_run(history_cleanup):
    migration = _migration("commits", lambda session: session.commit())

    with session_ctx() as session:
        with pytest.raises(runner.MigrationCommitError):
            runner.run_migration(session, migration)
        session.rollback()
        assert _applied_count(session, migration) == 0


def test_runner_refuses_a_commit_inside_dry_run():
    migration = _migration(
        "dry_run_commits",
        lambda session: None,
        dry_run=lambda session: session.commit(),
    )

    with session_ctx() as session:
        with pytest.raises(runner.MigrationCommitError):
            runner.dry_run_migration(session, migration)


def test_legacy_commit_allowlist_names_registered_migrations():
    registered = {migration.id for migration in list_migrations()}
    assert runner.COMMITS_INSIDE_RUN <= registered


def test_force_is_refused_for_an_applied_migration_not_rerun_safe(history_cleanup):
    calls = []
    migration = _migration("unsafe", lambda session: calls.append("run"))

    with session_ctx() as session:
        runner.run_migration(session, migration)
        with pytest.raises(ValueError, match="not marked rerun_safe"):
            runner.run_migration(session, migration, force=True)

    assert calls == ["run"]


def test_force_reruns_a_rerun_safe_migration(history_cleanup):
    calls = []
    migration = _migration("safe", lambda session: calls.append("run"), rerun_safe=True)

    with session_ctx() as session:
        runner.run_migration(session, migration)
        assert runner.run_migration(session, migration, force=True) is True
        assert _applied_count(session, migration) == 2

    assert calls == ["run", "run"]


def test_force_on_an_unapplied_migration_just_runs(history_cleanup):
    migration = _migration("fresh", lambda session: None)

    with session_ctx() as session:
        assert runner.run_migration(session, migration, force=True) is True


def test_run_all_force_refuses_before_running_anything(history_cleanup, monkeypatch):
    calls = []
    safe = _migration("all_safe", lambda s: calls.append("safe"), rerun_safe=True)
    unsafe = _migration("all_unsafe", lambda s: calls.append("unsafe"))

    with session_ctx() as session:
        runner.run_migration(session, safe)
        runner.run_migration(session, unsafe)
        calls.clear()

        monkeypatch.setattr(runner, "list_migrations", lambda: [safe, unsafe])
        with pytest.raises(ValueError, match="all_unsafe"):
            runner.run_all(
                session, force=True, allowed_alembic_revisions={APPLIED_REVISION}
            )

    assert calls == []


# ==============================================================================
# Registry conventions
# ==============================================================================

# Registered before the scaffold existed. Frozen: every migration added after
# BDMS-1624 must be built with planned_migration, which also gives it a dry run.
# Do not add to this set.
BEFORE_SCAFFOLD = frozenset(
    {
        "20260205_0001_move_nma_location_notes",
        "20260714_0001_publish_project_areas",
        "20260819_0001_drop_unknown_alternate_ids",
        "20260820_0001_backfill_acoustic_data_maturity",
        "20260901_0001_backfill_lexicon_category_descriptions",
        "20260905_0003_group_table_parity_with_staging",
        "20260914_0001_convert_well_inventory_casing_diameter",
        "20260916_0001_seed_epa_regulatory_limits",
        "20261002_0001_correct_olwc_well_depth_and_mp_height",
        "20261105_0001_backfill_stratigraphic_intervals",
        "20261110_0001_backfill_imported_water_level_release_status",
    }
)


def test_every_new_migration_uses_the_scaffold():
    not_scaffolded = {
        m.id
        for m in list_migrations()
        if m.id not in BEFORE_SCAFFOLD and not is_scaffolded(m)
    }
    assert not not_scaffolded, (
        f"Data migrations not built with planned_migration: {sorted(not_scaffolded)}. "
        "Start from data_migrations/migrations/_template.py; see "
        "docs/data-migrations.md."
    )


def test_scaffold_detection():
    assert is_scaffolded(_fake_migration([], []))
    assert not is_scaffolded(_migration("plain", lambda session: None))


def test_before_scaffold_names_registered_migrations():
    registered = {migration.id for migration in list_migrations()}
    assert BEFORE_SCAFFOLD <= registered


def test_migration_ids_match_their_module_names():
    from data_migrations.registry import _discover_migration_modules

    for module_path in _discover_migration_modules():
        module = importlib.import_module(module_path)
        assert module.MIGRATION.id == module_path.rsplit(".", 1)[1]
