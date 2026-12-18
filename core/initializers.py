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
import os
from pathlib import Path

from fastapi_pagination import add_pagination
from sqlalchemy import text, select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DatabaseError

from db import Base
from db.engine import session_ctx
from db.lexicon import (
    LexiconCategory,
    LexiconTerm,
    LexiconTermCategoryAssociation,
)
from db.parameter import Parameter
from db.regulatory_limit import RegulatoryLimit


def init_parameter(path: str = None) -> None:
    """
    Populate the parameter table to allow their use in creating and editing
    observations
    """
    if path is None:
        path = Path(__file__).parent / "parameter.json"

    with open(path) as f:
        import json

        default_parameter = json.load(f)

    with session_ctx() as session:
        # A parameter is identified by name and matrix, so skip the ones
        # already stored instead of tripping the unique constraint.
        parameter_identity_query = select(
            Parameter.parameter_name,
            Parameter.matrix,
        )
        existing = set(session.execute(parameter_identity_query).all())

        for param in default_parameter:
            if (param["parameter_name"], param["matrix"]) in existing:
                continue
            try:
                parameter_obj = Parameter(
                    parameter_name=param["parameter_name"],
                    matrix=param["matrix"],
                    parameter_type=param["parameter_type"],
                    cas_number=param["cas_number"],
                    default_unit=param["default_unit"],
                )
                session.add(parameter_obj)
                session.commit()
            except DatabaseError as e:
                name = param["parameter_name"]
                print(f"Failed to add parameter {name}: error: {e}")
                session.rollback()


def load_regulatory_limits(path: str = None) -> list[dict]:
    if path is None:
        path = Path(__file__).parent / "regulatory_limit.json"

    with open(path) as f:
        import json

        return json.load(f)


def add_regulatory_limits(session, limits: list[dict]) -> int:
    """
    Add the limits not already stored and return how many were added. Does not
    commit.

    A limit is identified by its parameter, source and type, so re-running
    leaves existing rows alone -- including one whose value was since edited.
    Each limit names its parameter by name and matrix; the parameter must
    already exist.
    """
    parameter_ids = {
        (name, matrix): pid
        for pid, name, matrix in session.execute(
            select(Parameter.id, Parameter.parameter_name, Parameter.matrix)
        ).all()
    }
    existing = set(
        session.execute(
            select(
                RegulatoryLimit.parameter_id,
                RegulatoryLimit.limit_source,
                RegulatoryLimit.limit_type,
            )
        ).all()
    )

    added = 0
    for limit in limits:
        key = (limit["parameter_name"], limit["matrix"])
        if key not in parameter_ids:
            raise ValueError(f"No parameter {key} for regulatory limit {limit}")
        parameter_id = parameter_ids[key]
        if (parameter_id, limit["limit_source"], limit["limit_type"]) in existing:
            continue
        session.add(
            RegulatoryLimit(
                parameter_id=parameter_id,
                limit_source=limit["limit_source"],
                limit_type=limit["limit_type"],
                limit_value=limit["limit_value"],
                limit_unit=limit["limit_unit"],
                release_status="public",
            )
        )
        added += 1
    session.flush()
    return added


def init_regulatory_limit(path: str = None) -> None:
    """
    Populate the regulatory_limit table. Run after init_parameter, which
    creates the parameters the limits point at.
    """
    limits = load_regulatory_limits(path)
    with session_ctx() as session:
        add_regulatory_limits(session, limits)
        session.commit()


def erase_and_rebuild_db():
    with session_ctx() as session:
        session.execute(text("DROP SCHEMA public CASCADE"))
        session.execute(text("CREATE SCHEMA public"))
        session.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        session.commit()
        Base.metadata.drop_all(session.bind)
        Base.metadata.create_all(session.bind)

    init_lexicon()
    init_parameter()
    init_regulatory_limit()


def init_lexicon(path: str = None) -> None:
    if path is None:
        path = Path(__file__).parent / "lexicon.json"

    with open(path) as f:
        import json

        default_lexicon = json.load(f)

    with session_ctx() as session:
        terms = default_lexicon["terms"]
        categories = default_lexicon["categories"]
        category_names = [category["name"] for category in categories]
        existing_categories = dict(
            session.execute(
                select(LexiconCategory.name, LexiconCategory.id).where(
                    LexiconCategory.name.in_(category_names)
                )
            ).all()
        )
        category_rows = [
            {"name": category["name"], "description": category["description"]}
            for category in categories
        ]
        if category_rows:
            # Insert every category, not just the missing ones, so that a
            # category seeded before it had a description gets backfilled.
            # coalesce keeps a description already in the database, so an
            # edit made through /lexicon survives re-running the seed.
            stmt = insert(LexiconCategory).values(category_rows)
            session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["name"],
                    set_={
                        "description": func.coalesce(
                            LexiconCategory.description,
                            stmt.excluded.description,
                        )
                    },
                )
            )
            session.commit()
            existing_categories = dict(
                session.execute(
                    select(LexiconCategory.name, LexiconCategory.id).where(
                        LexiconCategory.name.in_(category_names)
                    )
                ).all()
            )

        term_names = [term_dict["term"] for term_dict in terms]
        existing_terms = dict(
            session.execute(
                select(LexiconTerm.term, LexiconTerm.id).where(
                    LexiconTerm.term.in_(term_names)
                )
            ).all()
        )
        term_rows = [
            {"term": term_dict["term"], "definition": term_dict["definition"]}
            for term_dict in terms
            if term_dict["term"] not in existing_terms
        ]
        if term_rows:
            session.execute(
                insert(LexiconTerm)
                .values(term_rows)
                .on_conflict_do_nothing(index_elements=["term"])
            )
            session.commit()
            existing_terms = dict(
                session.execute(
                    select(LexiconTerm.term, LexiconTerm.id).where(
                        LexiconTerm.term.in_(term_names)
                    )
                ).all()
            )

        term_ids = [existing_terms.get(term_name) for term_name in term_names]
        category_ids = list(map(existing_categories.get, category_names))
        existing_links = set()
        if term_ids and category_ids:
            existing_links = set(
                session.execute(
                    select(
                        LexiconTermCategoryAssociation.term_id,
                        LexiconTermCategoryAssociation.category_id,
                    ).where(
                        LexiconTermCategoryAssociation.term_id.in_(
                            list(filter(None, term_ids))
                        ),
                        LexiconTermCategoryAssociation.category_id.in_(
                            [
                                category_id
                                for category_id in category_ids
                                if category_id is not None
                            ]
                        ),
                    )
                ).all()
            )

        association_rows = []
        seen_links = set()
        for term_dict in terms:
            term_id = existing_terms.get(term_dict["term"])
            if term_id is None:
                continue
            for category in term_dict["categories"]:
                category_id = existing_categories.get(category)
                if category_id is None:
                    continue
                key = (term_id, category_id)
                if key in existing_links or key in seen_links:
                    continue
                seen_links.add(key)
                association_rows.append(
                    {"term_id": term_id, "category_id": category_id}
                )

        if association_rows:
            session.execute(
                insert(LexiconTermCategoryAssociation).values(association_rows)
            )
            session.commit()


def register_api_routes(app):
    if getattr(app.state, "api_routes_registered", False):
        return

    from api.group import router as group_router
    from api.contact import router as contact_router
    from api.location import router as location_router
    from api.thing import router as thing_router
    from api.sensor import router as sensor_router

    from api.sample import router as sample_router
    from api.observation import router as observation_router

    from api.lexicon import router as lexicon_router

    from api.publication import router as publication_router
    from api.author import router as author_router
    from api.asset import router as asset_router
    from api.api_key import router as api_key_router
    from api.search import router as search_router
    from api.geospatial import router as geospatial_router
    from api.ngwmn import router as ngwmn_router
    from api.feedback import router as feedback_router
    from api.geocode import router as geocode_router
    from api.sensor_health import router as sensor_health_router
    from api.disclaimer import router as disclaimer_router
    from api.geothermal import router as geothermal_router
    from api.chemistry import router as chemistry_router
    from api.gis_artifacts import router as gis_artifacts_router
    from api.regulatory_limit import router as regulatory_limit_router

    app.include_router(asset_router)
    app.include_router(api_key_router)
    app.include_router(chemistry_router)
    app.include_router(author_router)
    app.include_router(contact_router)
    app.include_router(disclaimer_router)
    app.include_router(geospatial_router)
    app.include_router(gis_artifacts_router)
    app.include_router(group_router)
    app.include_router(lexicon_router)
    app.include_router(location_router)
    app.include_router(observation_router)
    app.include_router(publication_router)
    app.include_router(regulatory_limit_router)
    app.include_router(sample_router)
    app.include_router(sensor_router)
    app.include_router(search_router)
    # geothermal shares the /thing prefix; register before thing_router so its
    # explicit /thing/geothermal-well routes take precedence over /thing/{id}
    app.include_router(geothermal_router)
    app.include_router(thing_router)
    app.include_router(ngwmn_router)
    app.include_router(feedback_router)
    app.include_router(geocode_router)
    app.include_router(sensor_health_router)
    add_pagination(app)
    app.state.api_routes_registered = True


def configure_cors_middleware(app):
    from starlette.middleware.cors import CORSMiddleware

    if not getattr(app.state, "cors_middleware_configured", False):
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        app.state.cors_middleware_configured = True


def configure_apitally_middleware(app):
    apitally_client_id = os.environ.get("APITALLY_CLIENT_ID")
    if apitally_client_id and not getattr(
        app.state, "apitally_middleware_configured", False
    ):
        from apitally.fastapi import ApitallyMiddleware

        app.add_middleware(
            ApitallyMiddleware,
            client_id=apitally_client_id,
            env=os.environ.get("ENVIRONMENT"),
            enable_request_logging=True,
            log_request_headers=True,
            log_request_body=True,
            log_response_body=True,
            capture_logs=True,
            capture_traces=False,
        )
        app.state.apitally_middleware_configured = True


def configure_middleware(app):
    configure_cors_middleware(app)
    configure_apitally_middleware(app)


# ============= EOF =============================================
