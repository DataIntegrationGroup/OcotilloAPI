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
Publish, range-delete, and per-reading read/edit/delete for corrected
transducer series.

Orchestration only: load the well, deployment, and colliding blocks, hand the
decisions to ``domain.hydrograph``, persist the result. See
``docs/hydrograph-correction-publish.md`` for the endpoint contract.
"""

from datetime import datetime

from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.orm import Session
from starlette.status import (
    HTTP_404_NOT_FOUND,
    HTTP_409_CONFLICT,
    HTTP_422_UNPROCESSABLE_CONTENT,
)

from db import Thing
from db.deployment import Deployment
from db.transducer import TransducerObservation, TransducerObservationBlock
from domain.hydrograph import (
    HydrographError,
    derive_block_span,
    narrowed_block_span,
    readings_by_owning_block,
    resolve_deployment_id,
    split_around_span,
    validate_delete_range,
)
from schemas.transducer import (
    DeletedTransducerObservationsResponse,
    OverlappingBlock,
    PublishedTransducerBlockResponse,
    ReviewedTransducerBlockResponse,
    ReviewTransducerBlock,
    TransducerObservationBlockResponse,
    TransducerObservationDetailResponse,
    TransducerObservationResponse,
    UpdateTransducerObservation,
)
from services.exceptions_helper import PydanticStyleException

# A published block has not been reviewed by anyone yet, which on USGS terms is
# exactly `provisional`. Once a reviewer marks the block `approved` the readings
# follow. Derived rather than sent by the client so the two axes cannot be set
# to contradict each other on the way in.
_MATURITY_FOR_REVIEW_STATUS = {"approved": "approved"}
_DEFAULT_MATURITY = "provisional"


def _not_found(field: str, value, message: str):
    return PydanticStyleException(
        status_code=HTTP_404_NOT_FOUND,
        detail=[
            {
                "loc": ["body", field],
                "msg": message,
                "type": "value_error",
                "input": value,
            }
        ],
    )


def _unprocessable(loc: list, value, message: str):
    return PydanticStyleException(
        status_code=HTTP_422_UNPROCESSABLE_CONTENT,
        detail=[
            {
                "loc": loc,
                "msg": message,
                "type": "value_error",
                "input": value,
            }
        ],
    )


def _enum_value(value):
    """Unwrap a lexicon-backed enum member to the term the column stores."""
    return getattr(value, "value", value)


def _lock_series(session: Session, thing_id: int, parameter_id: int) -> None:
    """
    Serialize writers against one well's series for the rest of the transaction.

    Both the publish overlap check and the delete reconciliation read state,
    decide, and then write -- and neither decision survives a concurrent writer.
    Two publishes with different timestamps but overlapping spans each see no
    existing block and both commit, because the unique constraints only catch
    identical spans and identical readings; the inclusive reader then has two
    blocks claiming the same instants. Two deletes each compute survivors from
    a snapshot the other is invalidating, and the later update can widen a block
    back over readings the earlier one removed.

    An advisory lock rather than row locks: on publish there is no row to lock
    yet -- the conflict is with a block that does not exist -- so the thing being
    guarded is the (well, parameter) series itself, not any row. Transaction
    scoped, so it releases on commit or rollback with no unlock path to forget.
    Publish and delete take the same key in the same order, so they serialize
    against each other and cannot deadlock against one another.
    """
    session.execute(
        text("SELECT pg_advisory_xact_lock(:thing_id, :parameter_id)"),
        {"thing_id": thing_id, "parameter_id": parameter_id},
    )


def _deployment_ids_for_thing(session: Session, thing_id: int) -> list[int]:
    return list(
        session.scalars(
            select(Deployment.id).where(Deployment.thing_id == thing_id)
        ).all()
    )


def _overlapping_blocks(
    session: Session,
    thing_id: int,
    parameter_id: int,
    span_start: datetime,
    span_end: datetime,
) -> list[TransducerObservationBlock]:
    """
    Blocks whose closed span shares an instant with ``[span_start, span_end]``.

    Inclusive on both ends, matching the block reader rather than
    ``TransducerObservationBlock.overlaps``. See ``domain.hydrograph``.
    """
    return list(
        session.scalars(
            select(TransducerObservationBlock)
            .where(
                TransducerObservationBlock.thing_id == thing_id,
                TransducerObservationBlock.parameter_id == parameter_id,
                TransducerObservationBlock.start_datetime <= span_end,
                TransducerObservationBlock.end_datetime >= span_start,
            )
            .order_by(TransducerObservationBlock.start_datetime)
        ).all()
    )


def publish_transducer_block(
    session: Session,
    payload,
    parameter_id: int,
    user=None,
    replace_overlapping: bool = False,
) -> PublishedTransducerBlockResponse:
    """
    Create one block and all of its readings, or nothing.

    The block's span is derived from the readings -- a client-supplied span
    wider than the data would attach unrelated readings to the block.

    ``parameter_id`` is the parameter this route is scoped to, resolved by the
    caller; the payload's own ``parameter_id`` is checked against it rather than
    trusted.
    """
    thing = session.get(Thing, payload.thing_id)
    if thing is None:
        raise _not_found(
            "thing_id", payload.thing_id, f"Thing {payload.thing_id} not found"
        )

    # The read and delete routes on this path resolve the groundwater level
    # parameter themselves, so a block published under any other parameter would
    # be invisible to both -- a 201 for data that can then never be listed or
    # removed here. The field stays in the request because the contract has the
    # client state it explicitly rather than inherit a server-side default; it
    # is validated, not obeyed.
    if payload.parameter_id != parameter_id:
        raise _unprocessable(
            ["body", "parameter_id"],
            payload.parameter_id,
            f"This route publishes parameter {parameter_id} only; the read and "
            f"delete routes on this path would not see parameter "
            f"{payload.parameter_id}",
        )

    span_start, span_end = derive_block_span(
        [measurement.observation_datetime for measurement in payload.measurements]
    )

    deployment_id = _resolve_deployment(session, payload, span_start, span_end)

    # Everything from here reads state and then writes based on it, so no other
    # writer may touch this series until the transaction ends.
    _lock_series(session, payload.thing_id, payload.parameter_id)

    existing = _overlapping_blocks(
        session, payload.thing_id, payload.parameter_id, span_start, span_end
    )
    if existing and not replace_overlapping:
        raise _overlap_conflict(existing)

    if existing:
        _replace_within_span(
            session,
            payload.thing_id,
            payload.parameter_id,
            existing,
            span_start,
            span_end,
        )

    # Readings can outlive the block that covered them -- nothing links the two
    # tables, so a block deleted by hand leaves its observations behind, where
    # the reader ignores them but the storage constraint still sees them. Insert
    # would abort the transaction on the first collision with a message naming
    # the constraint, so check first and say what is actually in the way.
    _reject_colliding_observations(
        session, deployment_id, payload.parameter_id, span_start, span_end
    )

    review_status = _enum_value(payload.review_status)
    data_maturity = _MATURITY_FOR_REVIEW_STATUS.get(review_status, _DEFAULT_MATURITY)

    block = TransducerObservationBlock(
        thing_id=payload.thing_id,
        parameter_id=payload.parameter_id,
        review_status=review_status,
        review_state=data_maturity,
        release_status=_enum_value(payload.release_status),
        start_datetime=span_start,
        end_datetime=span_end,
        source_file=payload.provenance.source_file,
        source_kind=payload.provenance.source_kind,
        corrections=payload.provenance.corrections or None,
        comment=payload.provenance.notes,
    )
    _stamp_created_by(block, user)
    session.add(block)
    session.flush()

    release_status = _enum_value(payload.release_status)
    created_by_id, created_by_name = _created_by(user)

    rows = [
        {
            "parameter_id": payload.parameter_id,
            "deployment_id": deployment_id,
            "observation_datetime": measurement.observation_datetime,
            "value": measurement.value,
            "note": measurement.note,
            "data_maturity": data_maturity,
            "review_state": data_maturity,
            "release_status": release_status,
            "created_by_id": created_by_id,
            "created_by_name": created_by_name,
        }
        for measurement in payload.measurements
    ]
    # RETURNING is what makes this fast. A plain executemany goes through
    # pg8000 one row per round trip -- about 10 ms a row over a 2 ms network, so
    # a few hundred readings are noticeable and a 47k-row file outlasts the
    # request timeout -- whereas with RETURNING SQLAlchemy batches the rows into
    # multi-row INSERT statements (``insertmanyvalues``, 1000 rows a statement).
    # The ids are not used; do not drop the clause as unused.
    session.execute(
        insert(TransducerObservation).returning(TransducerObservation.id), rows
    )

    session.commit()
    session.refresh(block)

    return PublishedTransducerBlockResponse(
        block=TransducerObservationBlockResponse.model_validate(block),
        observation_count=len(rows),
        thing_id=payload.thing_id,
        deployment_id=deployment_id,
    )


def _resolve_deployment(session, payload, span_start, span_end) -> int:
    if payload.deployment_id is not None:
        deployment = session.get(Deployment, payload.deployment_id)
        if deployment is None:
            raise _not_found(
                "deployment_id",
                payload.deployment_id,
                f"Deployment {payload.deployment_id} not found",
            )
        if deployment.thing_id != payload.thing_id:
            raise _unprocessable(
                ["body", "deployment_id"],
                payload.deployment_id,
                f"Deployment {payload.deployment_id} belongs to thing "
                f"{deployment.thing_id}, not {payload.thing_id}",
            )
        return payload.deployment_id

    candidates = session.execute(
        select(
            Deployment.id, Deployment.installation_date, Deployment.removal_date
        ).where(Deployment.thing_id == payload.thing_id)
    ).all()

    try:
        return resolve_deployment_id(
            [tuple(row) for row in candidates], span_start, span_end
        )
    except HydrographError as err:
        raise _unprocessable(["body", "deployment_id"], None, str(err))


def _overlap_conflict(blocks: list[TransducerObservationBlock]):
    overlapping = [
        OverlappingBlock.model_validate(block, from_attributes=True).model_dump(
            mode="json"
        )
        for block in blocks
    ]
    ids = ", ".join(str(block.id) for block in blocks)
    return PydanticStyleException(
        status_code=HTTP_409_CONFLICT,
        detail=[
            {
                "loc": ["body", "measurements"],
                "msg": (
                    f"Time span overlaps existing block(s) {ids}. Retry with "
                    "?replace_overlapping=true to replace the stored readings "
                    "in this span."
                ),
                "type": "value_error",
                "input": {"overlapping_blocks": overlapping},
            }
        ],
    )


def _replace_within_span(
    session: Session,
    thing_id: int,
    parameter_id: int,
    blocks: list[TransducerObservationBlock],
    span_start: datetime,
    span_end: datetime,
) -> None:
    """
    Make room for a replacing publish: delete the stored readings inside the
    new span, and fit each overlapping block to what it has left.

    Only the new span is cleared. A block is one earlier logger file, often
    months or years long, and the replacement is usually a corrected stretch
    of it -- deleting whole blocks dropped every reading outside that stretch
    (BDMS-1541). Per block, by what survives on each side of the span
    (``domain.hydrograph.split_around_span``):

    - nothing: the block is deleted;
    - one side: the block is narrowed to it;
    - both sides: the block is split. It keeps the part before the span, and a
      copy carrying the same review status, provenance, and author takes the
      part after, so neither part's span reaches over the new block.
    """
    deployment_ids = _deployment_ids_for_thing(session, thing_id)

    if deployment_ids:
        for block in blocks:
            session.execute(
                delete(TransducerObservation).where(
                    TransducerObservation.deployment_id.in_(deployment_ids),
                    TransducerObservation.parameter_id == parameter_id,
                    TransducerObservation.observation_datetime
                    >= max(block.start_datetime, span_start),
                    TransducerObservation.observation_datetime
                    <= min(block.end_datetime, span_end),
                )
            )

    # Blocks can overlap (the legacy transfer wrote an approved and a
    # not-reviewed block per well over interleaved readings), so each survivor
    # is fitted only to the block the reader shows it under. Every block
    # touching the affected range takes part in that choice, including ones
    # the new span does not reach, but only the overlapping ones change.
    range_start = min(block.start_datetime for block in blocks)
    range_end = max(block.end_datetime for block in blocks)
    surviving = (
        list(
            session.scalars(
                select(TransducerObservation.observation_datetime).where(
                    TransducerObservation.deployment_id.in_(deployment_ids),
                    TransducerObservation.parameter_id == parameter_id,
                    TransducerObservation.observation_datetime >= range_start,
                    TransducerObservation.observation_datetime <= range_end,
                )
            ).all()
        )
        if deployment_ids
        else []
    )
    candidates = session.execute(
        select(
            TransducerObservationBlock.id,
            TransducerObservationBlock.start_datetime,
            TransducerObservationBlock.end_datetime,
        ).where(
            TransducerObservationBlock.thing_id == thing_id,
            TransducerObservationBlock.parameter_id == parameter_id,
            TransducerObservationBlock.start_datetime <= range_end,
            TransducerObservationBlock.end_datetime >= range_start,
        )
    ).all()
    owned = readings_by_owning_block(surviving, [tuple(row) for row in candidates])

    for block in blocks:
        head, tail = split_around_span(owned.get(block.id, []), span_start, span_end)

        if head is None and tail is None:
            session.delete(block)
            continue

        if head is not None and tail is not None:
            session.add(_block_part(block, tail))

        block.start_datetime, block.end_datetime = head or tail

    session.flush()


def _block_part(
    block: TransducerObservationBlock, span: tuple[datetime, datetime]
) -> TransducerObservationBlock:
    """
    A copy of ``block`` over ``span``: the part of a split block after the
    replacing series. It is the same published data, so it keeps the original's
    review status, provenance, author, and reviewer rather than the replacer's.
    """
    start, end = span
    return TransducerObservationBlock(
        thing_id=block.thing_id,
        parameter_id=block.parameter_id,
        review_status=block.review_status,
        review_state=block.review_state,
        release_status=block.release_status,
        start_datetime=start,
        end_datetime=end,
        comment=block.comment,
        source_file=block.source_file,
        source_kind=block.source_kind,
        corrections=block.corrections,
        reviewer_id=block.reviewer_id,
        created_by_id=block.created_by_id,
        created_by_name=block.created_by_name,
        # A review records the reviewer here (``review_transducer_block``), so
        # without these the approved tail would lose who approved it.
        updated_by_id=block.updated_by_id,
        updated_by_name=block.updated_by_name,
    )


def _reject_colliding_observations(
    session: Session,
    deployment_id: int,
    parameter_id: int,
    span_start: datetime,
    span_end: datetime,
) -> None:
    collisions = session.scalar(
        select(TransducerObservation.observation_datetime)
        .where(
            TransducerObservation.deployment_id == deployment_id,
            TransducerObservation.parameter_id == parameter_id,
            TransducerObservation.observation_datetime >= span_start,
            TransducerObservation.observation_datetime <= span_end,
        )
        .order_by(TransducerObservation.observation_datetime)
        .limit(1)
    )
    if collisions is None:
        return

    raise PydanticStyleException(
        status_code=HTTP_409_CONFLICT,
        detail=[
            {
                "loc": ["body", "measurements"],
                "msg": (
                    f"Deployment {deployment_id} already has readings in this "
                    f"time span (earliest {collisions.isoformat()}) that no block "
                    "covers. Delete them by range before publishing."
                ),
                "type": "value_error",
                "input": {"deployment_id": deployment_id},
            }
        ],
    )


def delete_transducer_observations(
    session: Session,
    thing_id: int,
    parameter_id: int,
    start_time: datetime,
    end_time: datetime,
) -> DeletedTransducerObservationsResponse:
    """
    Delete every reading for a well inside a closed time range, then reconcile
    the blocks that covered them.

    Scoped exactly like the ``GET`` on the same path, so the set a client
    previews is the set this removes. There is deliberately no unbounded form.
    """
    thing = session.get(Thing, thing_id)
    if thing is None:
        raise _not_found("thing_id", thing_id, f"Thing {thing_id} not found")

    try:
        validate_delete_range(start_time, end_time)
    except HydrographError as err:
        raise _unprocessable(["query", "end_time"], end_time.isoformat(), str(err))

    _lock_series(session, thing_id, parameter_id)

    deployment_ids = _deployment_ids_for_thing(session, thing_id)
    if not deployment_ids:
        return DeletedTransducerObservationsResponse(
            deleted_observation_count=0,
            deleted_block_ids=[],
            updated_block_ids=[],
            thing_id=thing_id,
        )

    # Read the affected blocks before deleting: after the readings are gone
    # there is nothing left to identify which blocks covered them.
    affected_blocks = _overlapping_blocks(
        session, thing_id, parameter_id, start_time, end_time
    )

    deleted = session.execute(
        delete(TransducerObservation).where(
            TransducerObservation.deployment_id.in_(deployment_ids),
            TransducerObservation.parameter_id == parameter_id,
            TransducerObservation.observation_datetime >= start_time,
            TransducerObservation.observation_datetime <= end_time,
        )
    )
    deleted_observation_count = deleted.rowcount or 0
    session.flush()

    deleted_block_ids, updated_block_ids = _reconcile_blocks(
        session, deployment_ids, parameter_id, affected_blocks
    )

    session.commit()

    return DeletedTransducerObservationsResponse(
        deleted_observation_count=deleted_observation_count,
        deleted_block_ids=deleted_block_ids,
        updated_block_ids=updated_block_ids,
        thing_id=thing_id,
    )


def _reconcile_blocks(
    session: Session,
    deployment_ids: list[int],
    parameter_id: int,
    affected_blocks: list[TransducerObservationBlock],
) -> tuple[list[int], list[int]]:
    """
    Fit each block to the readings it still covers, after some were deleted.

    A block left with none is deleted; one left with some has its span narrowed
    to the survivors. Returns ``(deleted_block_ids, updated_block_ids)``. The
    caller holds the series lock and commits.
    """
    deleted_block_ids: list[int] = []
    updated_block_ids: list[int] = []

    for block in affected_blocks:
        surviving = list(
            session.scalars(
                select(TransducerObservation.observation_datetime).where(
                    TransducerObservation.deployment_id.in_(deployment_ids),
                    TransducerObservation.parameter_id == parameter_id,
                    TransducerObservation.observation_datetime >= block.start_datetime,
                    TransducerObservation.observation_datetime <= block.end_datetime,
                )
            ).all()
        )
        span = narrowed_block_span(surviving)

        if span is None:
            deleted_block_ids.append(block.id)
            session.execute(
                delete(TransducerObservationBlock).where(
                    TransducerObservationBlock.id == block.id
                )
            )
            continue

        new_start, new_end = span
        if (new_start, new_end) != (block.start_datetime, block.end_datetime):
            updated_block_ids.append(block.id)
            session.execute(
                update(TransducerObservationBlock)
                .where(TransducerObservationBlock.id == block.id)
                .values(start_datetime=new_start, end_datetime=new_end)
            )

    return deleted_block_ids, updated_block_ids


# ============= Single reading ===================================
# Addressed by id rather than by (well, time). Scoped to the route's parameter
# exactly like the list: a reading under any other parameter is a 404 here, so
# an id cannot reach data the list on the same path would never show.


def _observation_not_found(observation_id: int):
    return PydanticStyleException(
        status_code=HTTP_404_NOT_FOUND,
        detail=[
            {
                "loc": ["path", "observation_id"],
                "msg": f"Transducer observation {observation_id} not found",
                "type": "value_error",
                "input": observation_id,
            }
        ],
    )


def _load_observation(
    session: Session, observation_id: int, parameter_id: int
) -> tuple[TransducerObservation, int]:
    """The reading and the well its deployment is on, or a 404."""
    row = session.execute(
        select(TransducerObservation, Deployment.thing_id)
        .join(Deployment, Deployment.id == TransducerObservation.deployment_id)
        .where(
            TransducerObservation.id == observation_id,
            TransducerObservation.parameter_id == parameter_id,
        )
        # Callers re-read under the series lock; without this the identity map
        # would hand back the object from the first read with its old values.
        .execution_options(populate_existing=True)
    ).first()
    if row is None:
        raise _observation_not_found(observation_id)
    observation, thing_id = row
    return observation, thing_id


def _covering_block(
    session: Session, thing_id: int, parameter_id: int, instant: datetime
) -> TransducerObservationBlock | None:
    """
    The block the list reader would pair this reading with.

    Same rule as the reader: inclusive on both bounds, and the latest-starting
    block wins where two claim one instant, which publish's overlap check is
    there to prevent but legacy data may still carry.
    """
    return session.scalars(
        select(TransducerObservationBlock)
        .where(
            TransducerObservationBlock.thing_id == thing_id,
            TransducerObservationBlock.parameter_id == parameter_id,
            TransducerObservationBlock.start_datetime <= instant,
            TransducerObservationBlock.end_datetime >= instant,
        )
        .order_by(TransducerObservationBlock.start_datetime.desc())
        .limit(1)
    ).first()


def _detail(
    session: Session, observation: TransducerObservation, thing_id: int
) -> TransducerObservationDetailResponse:
    block = _covering_block(
        session, thing_id, observation.parameter_id, observation.observation_datetime
    )
    return TransducerObservationDetailResponse(
        observation=TransducerObservationResponse.model_validate(observation),
        block=(
            TransducerObservationBlockResponse.model_validate(block)
            if block is not None
            else None
        ),
        thing_id=thing_id,
    )


def get_transducer_observation(
    session: Session, observation_id: int, parameter_id: int
) -> TransducerObservationDetailResponse:
    """
    One reading and the block that covers it.

    ``block`` is None for a reading no block covers -- one left behind by a
    block deleted by hand. The list skips those, since it pairs every row with
    a block; addressed by id, reporting it as missing would hide a row that is
    still there and still holds its deployment/parameter/instant.
    """
    observation, thing_id = _load_observation(session, observation_id, parameter_id)
    return _detail(session, observation, thing_id)


def update_transducer_observation(
    session: Session,
    observation_id: int,
    parameter_id: int,
    payload: UpdateTransducerObservation,
    user=None,
) -> TransducerObservationDetailResponse:
    """
    Edit a reading's value, note, maturity, or release status in place.

    The timestamp, deployment, and parameter are not editable -- the schema
    refuses them. Nothing links a reading to its block but time, so moving one
    would drop it out of its block (invisible to the list) or into another
    block's span. Moving a reading is a delete and a republish.

    A changed value must carry a note. A NULL note means "as measured", so a
    hand-edited value without one would claim to be what the sensor recorded.
    """
    _, thing_id = _load_observation(session, observation_id, parameter_id)

    # Not for the spans -- an edit here moves none -- but so an edit cannot
    # land on a row a concurrent delete is removing, which would surface as a
    # stale-row 500 rather than a 404.
    _lock_series(session, thing_id, parameter_id)
    observation, _ = _load_observation(session, observation_id, parameter_id)
    updates = payload.model_dump(exclude_unset=True)

    value_changes = "value" in updates and updates["value"] != observation.value
    note_after = updates["note"] if "note" in updates else observation.note
    if value_changes and not note_after:
        raise _unprocessable(
            ["body", "note"],
            note_after,
            "A changed value needs a note saying why; a reading with no note "
            "reads as the value the sensor recorded",
        )

    for key, value in updates.items():
        setattr(observation, key, _enum_value(value))

    if "data_maturity" in updates:
        observation.review_state = _MATURITY_FOR_REVIEW_STATUS.get(
            observation.data_maturity, _DEFAULT_MATURITY
        )

    if isinstance(user, dict):
        observation.updated_by_id = user.get("sub")
        observation.updated_by_name = user.get("name")

    session.commit()
    session.refresh(observation)
    return _detail(session, observation, thing_id)


def delete_transducer_observation(
    session: Session, observation_id: int, parameter_id: int
) -> DeletedTransducerObservationsResponse:
    """
    Delete one reading and reconcile the block that covered it, exactly as a
    range delete over that one instant would -- but only this row, where a
    range over the instant would also take a second sensor's reading on the
    same well.
    """
    _, thing_id = _load_observation(session, observation_id, parameter_id)

    _lock_series(session, thing_id, parameter_id)

    # Re-read under the lock: a concurrent delete may have removed the row, or
    # a range delete narrowed the block, between the first read and the lock.
    observation, _ = _load_observation(session, observation_id, parameter_id)
    instant = observation.observation_datetime

    affected_blocks = _overlapping_blocks(
        session, thing_id, parameter_id, instant, instant
    )

    session.execute(
        delete(TransducerObservation).where(TransducerObservation.id == observation_id)
    )
    session.flush()

    deleted_block_ids, updated_block_ids = _reconcile_blocks(
        session,
        _deployment_ids_for_thing(session, thing_id),
        parameter_id,
        affected_blocks,
    )

    session.commit()

    return DeletedTransducerObservationsResponse(
        deleted_observation_count=1,
        deleted_block_ids=deleted_block_ids,
        updated_block_ids=updated_block_ids,
        thing_id=thing_id,
    )


# ============= Block review =====================================


def _block_not_found(block_id: int):
    return PydanticStyleException(
        status_code=HTTP_404_NOT_FOUND,
        detail=[
            {
                "loc": ["path", "block_id"],
                "msg": f"Transducer observation block {block_id} not found",
                "type": "value_error",
                "input": block_id,
            }
        ],
    )


def _load_block(
    session: Session, block_id: int, parameter_id: int
) -> TransducerObservationBlock:
    block = session.scalars(
        select(TransducerObservationBlock)
        .where(
            TransducerObservationBlock.id == block_id,
            TransducerObservationBlock.parameter_id == parameter_id,
        )
        .execution_options(populate_existing=True)
    ).first()
    if block is None:
        raise _block_not_found(block_id)
    return block


def review_transducer_block(
    session: Session,
    block_id: int,
    parameter_id: int,
    payload: ReviewTransducerBlock,
    user=None,
) -> ReviewedTransducerBlockResponse:
    """
    Set a block's ``review_status`` and move every reading it covers to the
    matching ``data_maturity``, in one transaction.

    The same mapping publish uses, so a block approved here reads exactly like
    one published as approved: ``approved`` -> approved, anything else ->
    provisional. The readings are the ones the list pairs with this block --
    the well's deployments, this parameter, inside the block's closed span.

    Takes the series lock: a range delete narrowing this block, or a publish
    replacing it, would otherwise change which readings the span covers between
    reading it and updating them.
    """
    block = _load_block(session, block_id, parameter_id)
    thing_id = block.thing_id

    _lock_series(session, thing_id, parameter_id)
    block = _load_block(session, block_id, parameter_id)

    review_status = _enum_value(payload.review_status)
    data_maturity = _MATURITY_FOR_REVIEW_STATUS.get(review_status, _DEFAULT_MATURITY)
    updated_by_id, updated_by_name = _created_by(user)

    block.review_status = review_status
    block.review_state = data_maturity
    if updated_by_id is not None or updated_by_name is not None:
        block.updated_by_id = updated_by_id
        block.updated_by_name = updated_by_name

    updated_observation_count = 0
    deployment_ids = _deployment_ids_for_thing(session, thing_id)
    if deployment_ids:
        values = {"data_maturity": data_maturity, "review_state": data_maturity}
        if updated_by_id is not None or updated_by_name is not None:
            values.update(updated_by_id=updated_by_id, updated_by_name=updated_by_name)
        result = session.execute(
            update(TransducerObservation)
            .where(
                TransducerObservation.deployment_id.in_(deployment_ids),
                TransducerObservation.parameter_id == parameter_id,
                TransducerObservation.observation_datetime >= block.start_datetime,
                TransducerObservation.observation_datetime <= block.end_datetime,
            )
            .values(**values)
        )
        updated_observation_count = result.rowcount or 0

    session.commit()
    session.refresh(block)

    return ReviewedTransducerBlockResponse(
        block=TransducerObservationBlockResponse.model_validate(block),
        data_maturity=data_maturity,
        updated_observation_count=updated_observation_count,
    )


def _created_by(user) -> tuple[str | None, str | None]:
    if isinstance(user, dict):
        return user.get("sub"), user.get("name")
    return None, None


def _stamp_created_by(obj, user) -> None:
    created_by_id, created_by_name = _created_by(user)
    obj.created_by_id = created_by_id
    obj.created_by_name = created_by_name


# ============= EOF =============================================
