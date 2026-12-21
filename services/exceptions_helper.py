import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypedDict, TypeVar

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import Session
from starlette.status import HTTP_404_NOT_FOUND, HTTP_409_CONFLICT

ModelT = TypeVar("ModelT")


class PydanticDetailDict(TypedDict):
    loc: list
    msg: str
    type: str
    input: Any


class PydanticStyleException(HTTPException):
    """
    Exception to be raised for errors not handled by Pydantic to maintain
    the same style.
    """

    def __init__(
        self,
        status_code: int,
        detail: list[PydanticDetailDict],
    ):
        """
        The detail needs to be a list with the following keys:
            "loc": list
            "msg": string
            "type": string
            "input": Any
        """
        super().__init__(
            status_code=status_code,
            detail=detail,
        )


# ====== Single-error builders =================================================
# These return the exception rather than raising it, so the `raise` stays
# visible at the call site.


def pydantic_error(
    status_code: int, loc: list, msg: str, input_: Any, type_: str = "value_error"
) -> PydanticStyleException:
    """Build a `PydanticStyleException` holding one error."""
    return PydanticStyleException(
        status_code=status_code,
        detail=[{"loc": loc, "msg": msg, "type": type_, "input": input_}],
    )


def not_found(loc: list, msg: str, input_: Any) -> PydanticStyleException:
    return pydantic_error(HTTP_404_NOT_FOUND, loc, msg, input_)


def conflict(loc: list, msg: str, input_: Any) -> PydanticStyleException:
    return pydantic_error(HTTP_409_CONFLICT, loc, msg, input_)


# ====== Lookup ================================================================


def get_or_404(
    session: Session,
    model: type[ModelT],
    id_: Any,
    *,
    options: Sequence | None = None,
    where: Sequence | None = None,
) -> ModelT:
    """
    Get a record by ID, or raise a 404.

    `options` are loader options and `where` extra criteria; a record that
    exists but fails `where` is reported as not found.

    The 404 is a plain `HTTPException` with a string detail, which clients
    already rely on. Use `not_found` where the list-style detail is wanted.
    """
    if options or where:
        stmt = select(model).where(model.id == id_, *(where or ()))
        stmt = stmt.options(*(options or ()))
        # unique() is required when an option joined-loads a collection
        item = session.scalars(stmt).unique().one_or_none()
    else:
        item = session.get(model, id_)

    if item is None:
        raise HTTPException(
            status_code=HTTP_404_NOT_FOUND,
            detail=f"{model.__name__} with ID {id_} not found.",
        )
    return item


# ====== Database constraint errors ============================================


@dataclass(frozen=True)
class ConstraintRule:
    """
    How to report a violated constraint: the payload field at fault, and the
    message. The message is a template with a `{value}` placeholder, or a
    function, for the payload's value of that field.
    """

    field: str
    message: str | Callable[[Any], str]

    def to_exception(self, payload: Any) -> PydanticStyleException:
        value = getattr(payload, self.field, None)
        if callable(self.message):
            msg = self.message(value)
        else:
            msg = self.message.format(value=value)
        return conflict(["body", self.field], msg, {self.field: value})


_CONSTRAINT = re.compile(r'constraint "([^"]+)"')
_NOT_NULL = re.compile(r'null value in column "([^"]+)" of relation "([^"]+)"')


def constraint_message(error: DBAPIError) -> str:
    """The database's own message for an error, whichever driver raised it."""
    orig = getattr(error, "orig", None)
    args = getattr(orig, "args", None)
    # pg8000 puts the server's error fields in a dict, "M" being the message
    if args and isinstance(args[0], dict):
        return args[0].get("M", "")
    return str(orig or error)


def _violated_constraint(message: str) -> str | None:
    """
    The name of the constraint a database message reports as violated.

    Postgres does not name not-null constraints in the message, so those are
    identified as `table.column`.
    """
    if match := _CONSTRAINT.search(message):
        return match.group(1)
    if match := _NOT_NULL.search(message):
        column, table = match.groups()
        return f"{table}.{column}"
    return None


@contextmanager
def translate_db_errors(
    payload: Any,
    rules: Mapping[str, ConstraintRule],
    *,
    unmatched_as_conflict: bool = False,
) -> Iterator[None]:
    """
    Turn a constraint violation raised in the block into a 409 naming the
    payload field at fault.

    `rules` is keyed by constraint name, or by `table.column` for a not-null
    violation. An error no rule covers is re-raised unchanged, unless
    `unmatched_as_conflict` is set, in which case it becomes a 409 carrying the
    database's message.
    """
    try:
        yield
    except (IntegrityError, ProgrammingError) as error:
        message = constraint_message(error)
        rule = rules.get(_violated_constraint(message))
        if rule is not None:
            raise rule.to_exception(payload) from error
        if unmatched_as_conflict:
            raise conflict(["body"], message, {}) from error
        raise
