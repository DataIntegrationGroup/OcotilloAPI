"""Tests for the shared error builders and database error translation."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError, ProgrammingError

from api.asset import CONSTRAINT_RULES as ASSET_RULES
from api.contact import CONSTRAINT_RULES as CONTACT_RULES
from api.lexicon import CONSTRAINT_RULES as LEXICON_RULES
from api.sample import CONSTRAINT_RULES as SAMPLE_RULES
from api.thing import CONSTRAINT_RULES as THING_RULES
from db import Thing
from db.engine import session_ctx
from services.exceptions_helper import (
    PydanticStyleException,
    conflict,
    constraint_message,
    get_or_404,
    not_found,
    pydantic_error,
    translate_db_errors,
)


def _pg8000_error(message, cls=ProgrammingError):
    return cls("stmt", {}, Exception({"S": "ERROR", "M": message}))


def _fk_message(constraint):
    return (
        'insert or update on table "t" violates foreign key '
        f'constraint "{constraint}"'
    )


# ====== builders ==============================================================


def test_pydantic_error_shape():
    err = pydantic_error(400, ["file"], "bad", {"a": 1}, "custom")
    assert isinstance(err, PydanticStyleException)
    assert err.status_code == 400
    assert err.detail == [
        {"loc": ["file"], "msg": "bad", "type": "custom", "input": {"a": 1}}
    ]


@pytest.mark.parametrize("builder, status", [(not_found, 404), (conflict, 409)])
def test_status_builders(builder, status):
    err = builder(["path", "id"], "msg", 3)
    assert err.status_code == status
    assert err.detail == [
        {"loc": ["path", "id"], "msg": "msg", "type": "value_error", "input": 3}
    ]


# ====== get_or_404 ============================================================


def test_get_or_404_returns_record(water_well_thing):
    with session_ctx() as session:
        thing_id = water_well_thing.id
        assert get_or_404(session, Thing, thing_id).id == thing_id
        matching = [Thing.thing_type == "water well"]
        assert get_or_404(session, Thing, thing_id, where=matching).id == thing_id


def test_get_or_404_raises_string_detail():
    with session_ctx() as session:
        with pytest.raises(HTTPException) as exc:
            get_or_404(session, Thing, 99999999)
    assert exc.value.status_code == 404
    assert exc.value.detail == "Thing with ID 99999999 not found."


def test_get_or_404_where_excludes_record(water_well_thing):
    with session_ctx() as session:
        with pytest.raises(HTTPException) as exc:
            get_or_404(
                session,
                Thing,
                water_well_thing.id,
                where=[Thing.thing_type == "spring"],
            )
    assert exc.value.status_code == 404


# ====== translate_db_errors ===================================================


@pytest.mark.parametrize(
    "orig, expected",
    [
        (Exception({"M": "from pg8000"}), "from pg8000"),
        (Exception({"S": "ERROR"}), ""),
        (Exception("from psycopg"), "from psycopg"),
    ],
)
def test_constraint_message(orig, expected):
    assert constraint_message(IntegrityError("stmt", {}, orig)) == expected


@pytest.mark.parametrize("cls", [IntegrityError, ProgrammingError])
def test_matched_constraint_becomes_409(cls):
    error = _pg8000_error(_fk_message("email_contact_id_fkey"), cls)
    with pytest.raises(PydanticStyleException) as exc:
        with translate_db_errors(SimpleNamespace(contact_id=7), CONTACT_RULES):
            raise error
    assert exc.value.status_code == 409
    assert exc.value.detail == [
        {
            "loc": ["body", "contact_id"],
            "msg": "Contact with ID 7 not found.",
            "type": "value_error",
            "input": {"contact_id": 7},
        }
    ]
    assert exc.value.__cause__ is error


def test_not_null_violation_is_matched_by_table_and_column():
    error = _pg8000_error(
        'null value in column "thing_id" of relation "asset_thing_association" '
        "violates not-null constraint"
    )
    with pytest.raises(PydanticStyleException) as exc:
        with translate_db_errors(SimpleNamespace(thing_id=7), ASSET_RULES):
            raise error
    assert exc.value.detail[0]["msg"] == "Thing with ID 7 not found."


@pytest.mark.parametrize("rules", [ASSET_RULES, LEXICON_RULES])
@pytest.mark.parametrize(
    "error",
    [
        _pg8000_error(_fk_message("some_other_fkey")),
        ProgrammingError("stmt", {}, Exception("not a pg8000 error")),
    ],
)
def test_unmatched_error_is_reraised(rules, error):
    """These used to die on an unbound local, or on a non-pg8000 error."""
    with pytest.raises(ProgrammingError) as exc:
        with translate_db_errors(SimpleNamespace(), rules):
            raise error
    assert exc.value is error


def test_unmatched_error_as_conflict():
    message = _fk_message("some_other_fkey")
    with pytest.raises(PydanticStyleException) as exc:
        with translate_db_errors(
            SimpleNamespace(), SAMPLE_RULES, unmatched_as_conflict=True
        ):
            raise _pg8000_error(message)
    assert exc.value.status_code == 409
    assert exc.value.detail == [
        {"loc": ["body"], "msg": message, "type": "value_error", "input": {}}
    ]


def test_other_exceptions_pass_through():
    error = conflict(["body"], "raised inside the block", {})
    with pytest.raises(PydanticStyleException) as exc:
        with translate_db_errors(SimpleNamespace(), THING_RULES):
            raise error
    assert exc.value is error


@pytest.mark.parametrize(
    "rules, constraint, field, start, term",
    [
        (
            CONTACT_RULES,
            "contact_contact_type_fkey",
            "contact_type",
            "Invalid contact_type. Valid terms are: ",
            "Primary",
        ),
        (
            THING_RULES,
            "well_screen_screen_type_fkey",
            "screen_type",
            "bogus is an invalid screen type. Valid types are: ",
            "PVC",
        ),
    ],
)
def test_invalid_term_message_lists_valid_terms(rules, constraint, field, start, term):
    """Building these messages used to raise a TypeError."""
    with pytest.raises(PydanticStyleException) as exc:
        with translate_db_errors(SimpleNamespace(**{field: "bogus"}), rules):
            raise _pg8000_error(_fk_message(constraint))
    msg = exc.value.detail[0]["msg"]
    assert msg.startswith(start)
    assert term in msg.removeprefix(start).rstrip(".").split(" | ")
