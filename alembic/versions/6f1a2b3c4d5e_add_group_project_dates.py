"""Add optional project dates to groups.

Revision ID: 6f1a2b3c4d5e
Revises: 469c72f7c334
"""

from alembic import op
import sqlalchemy as sa

revision = "6f1a2b3c4d5e"
down_revision = "469c72f7c334"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("group", sa.Column("start_date", sa.Date(), nullable=True))
    op.add_column("group", sa.Column("end_date", sa.Date(), nullable=True))


def downgrade():
    op.drop_column("group", "end_date")
    op.drop_column("group", "start_date")
