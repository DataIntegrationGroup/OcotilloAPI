"""add review_state to ReviewStateMixin tables

Revision ID: b1c2d3e4f5a6
Revises: 21069ed8c72c
Create Date: 2026-12-11

Splits release_status's review half into review_state, per
docs/release-level-and-data-maturity-vocabulary.md. Only 3 tables get it:
observation, transducer_observation, transducer_observation_block.

Backfill source differs by table: transducer_observation has its own
data_maturity (approved->approved, NULL or 'provisional'->provisional);
transducer_observation_block has no data_maturity, only review_status
(approved->approved, not reviewed->provisional, same mapping as
services/transducer_helper.py's _MATURITY_FOR_REVIEW_STATUS); observation
has neither, only release_status (provisional->provisional,
published->unknown, final->approved, draft/public/private->provisional,
same as 73d27e78571a). Raises on anything unmapped, archived included --
same as 73d27e78571a, which never maps it either.

Exceptions, both decided on PR review, both running before their table's
generic mapping: a public legacy NM_Aquifer observation (nma_pk_waterlevels
set) is approved rather than provisional; same for a public legacy
transducer_observation reading (acoustic or pressure global_id set), which
the generic data_maturity mapping would otherwise leave provisional since
the transfer never set data_maturity on it.

observation is __versioned__, so its _version shadow table gets the
column too, same as 73d27e78571a.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "21069ed8c72c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CATEGORY = "review_state"
CATEGORY_DESCRIPTION = (
    "How far a record has been reviewed: provisional (not yet reviewed), "
    "approved (reviewed and confirmed), or unknown (review history "
    "undocumented)."
)
UNKNOWN_DEFINITION = (
    "Review state cannot be determined because its review history is "
    "undocumented or its source QA/QC cannot be confirmed."
)
CATEGORY_TERMS = ("provisional", "approved", "unknown")

DATA_MATURITY_TABLES = ("transducer_observation",)
BLOCK_REVIEW_STATUS_TABLES = ("transducer_observation_block",)
RELEASE_STATUS_TABLES = ("observation",)
TABLES = DATA_MATURITY_TABLES + BLOCK_REVIEW_STATUS_TABLES + RELEASE_STATUS_TABLES

VERSIONED_TABLES = ("observation",)


def upgrade() -> None:
    connection = op.get_bind()

    connection.execute(
        sa.text(
            "INSERT INTO lexicon_category (name, description) "
            "VALUES (:name, :description) ON CONFLICT (name) DO NOTHING"
        ),
        {"name": CATEGORY, "description": CATEGORY_DESCRIPTION},
    )
    connection.execute(
        sa.text(
            "INSERT INTO lexicon_term (term, definition) VALUES (:term, :definition) "
            "ON CONFLICT (term) DO NOTHING"
        ),
        {"term": "unknown", "definition": UNKNOWN_DEFINITION},
    )
    connection.execute(
        sa.text("""
            INSERT INTO lexicon_term_category_association (term_id, category_id)
            SELECT t.id, c.id
            FROM lexicon_term t, lexicon_category c
            WHERE t.term = ANY(:terms) AND c.name = :category
            ON CONFLICT DO NOTHING
            """),
        {"terms": list(CATEGORY_TERMS), "category": CATEGORY},
    )

    for table in TABLES:
        op.add_column(
            table,
            sa.Column("review_state", sa.String(length=100), nullable=True),
        )
        op.create_foreign_key(
            f"fk_{table}_review_state",
            table,
            "lexicon_term",
            ["review_state"],
            ["term"],
            onupdate="CASCADE",
        )

    for table in DATA_MATURITY_TABLES:
        connection.execute(
            sa.text(f"""
                UPDATE "{table}" SET review_state = 'approved'
                WHERE release_status = 'public'
                  AND (nma_waterlevelscontinuous_acoustic_global_id IS NOT NULL
                       OR nma_waterlevelscontinuous_pressure_global_id IS NOT NULL)
                """)
        )
        connection.execute(
            sa.text(
                f'UPDATE "{table}" SET review_state = :review_state '
                f"WHERE data_maturity = :data_maturity AND review_state IS NULL"
            ),
            {"data_maturity": "approved", "review_state": "approved"},
        )
        connection.execute(
            sa.text(
                f'UPDATE "{table}" SET review_state = :review_state '
                f"WHERE (data_maturity IS NULL OR data_maturity = 'provisional') "
                f"AND review_state IS NULL"
            ),
            {"review_state": "provisional"},
        )

        unaccounted = connection.execute(
            sa.text(
                f'SELECT data_maturity, COUNT(*) FROM "{table}" '
                f"WHERE review_state IS NULL GROUP BY data_maturity"
            )
        ).all()
        if unaccounted:
            raise RuntimeError(
                f"{table}: data_maturity value(s) not handled by this "
                f"migration, refusing to guess a review_state for them: "
                f"{dict(unaccounted)}"
            )

    for table in BLOCK_REVIEW_STATUS_TABLES:
        for review_status, review_state in (
            ("approved", "approved"),
            ("not reviewed", "provisional"),
        ):
            connection.execute(
                sa.text(
                    f'UPDATE "{table}" SET review_state = :review_state '
                    f"WHERE review_status = :review_status"
                ),
                {"review_status": review_status, "review_state": review_state},
            )

        unaccounted = connection.execute(
            sa.text(
                f'SELECT review_status, COUNT(*) FROM "{table}" '
                f"WHERE review_state IS NULL GROUP BY review_status"
            )
        ).all()
        if unaccounted:
            raise RuntimeError(
                f"{table}: review_status value(s) not handled by this "
                f"migration, refusing to guess a review_state for them: "
                f"{dict(unaccounted)}"
            )

    for table in RELEASE_STATUS_TABLES:
        connection.execute(
            sa.text(
                f'UPDATE "{table}" SET review_state = :review_state '
                f"WHERE nma_pk_waterlevels IS NOT NULL AND release_status = :release_status"
            ),
            {"release_status": "public", "review_state": "approved"},
        )

        for release_status, review_state in (
            ("provisional", "provisional"),
            ("published", "unknown"),
            ("final", "approved"),
            ("draft", "provisional"),
            ("public", "provisional"),
            ("private", "provisional"),
        ):
            connection.execute(
                sa.text(
                    f'UPDATE "{table}" SET review_state = :review_state '
                    f"WHERE release_status = :release_status AND review_state IS NULL"
                ),
                {"release_status": release_status, "review_state": review_state},
            )

        unaccounted = connection.execute(
            sa.text(
                f'SELECT release_status, COUNT(*) FROM "{table}" '
                f"WHERE review_state IS NULL GROUP BY release_status"
            )
        ).all()
        if unaccounted:
            raise RuntimeError(
                f"{table}: release_status value(s) not handled by this "
                f"migration, refusing to guess a review_state for them: "
                f"{dict(unaccounted)}"
            )

    for table in TABLES:
        op.alter_column(
            table, "review_state", nullable=False, server_default="provisional"
        )

    for table in VERSIONED_TABLES:
        op.add_column(
            f"{table}_version",
            sa.Column(
                "review_state",
                sa.String(length=100),
                sa.ForeignKey("lexicon_term.term", onupdate="CASCADE"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    for table in VERSIONED_TABLES:
        op.drop_column(f"{table}_version", "review_state")

    for table in TABLES:
        op.drop_constraint(f"fk_{table}_review_state", table, type_="foreignkey")
        op.drop_column(table, "review_state")

    # Lexicon terms/categories left in place -- same convention as 73d27e78571a.
