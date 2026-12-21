# ===============================================================================
# Copyright 2025 ross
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

from fastapi import APIRouter, Query, Response
from starlette.status import HTTP_201_CREATED

from api.pagination import CustomPage
from core.dependencies import (
    session_dependency,
    admin_dependency,
    editor_dependency,
    viewer_dependency,
)
from db.sample import Sample
from schemas import ResourceNotFoundResponse
from schemas.sample import CreateSample, SampleResponse, UpdateSample
from services.crud_helper import model_patcher, model_deleter, model_adder
from services.exceptions_helper import ConstraintRule, translate_db_errors
from services.sample_helper import (
    get_db_samples,
    get_sample_by_id_with_relationships,
)

router = APIRouter(
    prefix="/sample",
    tags=["sample"],
)


# TODO: add rules for the following database validations
# invalid sample_id
# invalid lexicon terms
# sample_date of the Sample model cannot be before the
# event_date of the FieldEvent model


CONSTRAINT_RULES = {
    "sample_sample_name_key": ConstraintRule(
        "sample_name", "Sample with sample_name {value} already exists."
    ),
    "sample_field_activity_id_fkey": ConstraintRule(
        "field_activity_id", "FieldActivity with ID {value} does not exist."
    ),
}


# ============= Post =============================================
@router.post("", status_code=HTTP_201_CREATED)
def add_sample(
    sample_data: CreateSample,
    session: session_dependency,
    user: admin_dependency,
) -> SampleResponse:
    """
    Endpoint to add a sample.
    """
    with translate_db_errors(sample_data, CONSTRAINT_RULES, unmatched_as_conflict=True):
        # since this is only one instance N+1 is not a concern for
        # FieldActivity, FieldEvent, and Thing
        return model_adder(session, Sample, sample_data, user=user)


# ============= Update =============================================
@router.patch("/{sample_id}", summary="Update Sample")
def update_sample(
    sample_id: int,
    sample_data: UpdateSample,
    session: session_dependency,
    user: editor_dependency,
) -> SampleResponse | ResourceNotFoundResponse:
    """
    Endpoint to update a sample.
    """
    with translate_db_errors(sample_data, CONSTRAINT_RULES, unmatched_as_conflict=True):
        # since this is only one instance N+1 is not a concern for
        # FieldActivity, FieldEvent, and Thing
        return model_patcher(
            session,
            Sample,
            sample_id,
            sample_data,
            user=user,
        )


# ============= Get =============================================
@router.get("", summary="Get Samples")
def get_samples(
    session: session_dependency,
    user: viewer_dependency,
    thing_id: int | None = None,
    sort: str = None,
    order: str = None,
    filter_: str = Query(alias="filter", default=None),
) -> CustomPage[SampleResponse]:
    """
    Endpoint to retrieve samples.
    """
    return get_db_samples(
        session,
        thing_id,
        sort=sort,
        order=order,
        filter_=filter_,
    )


@router.get("/{sample_id}", summary="Get Sample by ID")
def get_sample_by_id(
    sample_id: int,
    session: session_dependency,
    user: viewer_dependency,
) -> SampleResponse | ResourceNotFoundResponse:
    """
    Endpoint to retrieve a sample by its ID.
    """
    return get_sample_by_id_with_relationships(session, sample_id)


# ======= DELETE ===============================================================


@router.delete(
    "/{sample_id}",
    summary="Delete Sample by ID",
)
def delete_sample_by_id(
    sample_id: int,
    session: session_dependency,
    user: admin_dependency,
) -> Response:
    return model_deleter(session, Sample, sample_id)


# # ============= EOF =============================================
