"""The table of the offers, dataset_transfer_request, taken over from dataset

Revision ID: dataset_transfer0001_requests
Revises:
Create Date: 2026-10-25 21:30:00.000000

dataset made it (its 7e2d3e88f41c) and kept it up to 0.13.0; since 0.14.0
it is this feature's (DL-17), as uvl took featuremodel's feature_model
over (H4). A database dataset migrated has it already, with its offers and
their ids, and this feature's version table starts empty: the script finds
it there and leaves it alone, so nothing is created twice and no row moves.
A new database gets it here, as 7e2d3e88f41c made it, so the two end the
same, and dataset_transfer0002 gives both what DL-17 adds.

dataset 0.14.0 drops the table its own revision made when it holds no
offer and this feature has not taken it over (dataset0011); a product that
migrates this feature first, while dataset has not yet, keeps it.

The downgrade drops it only when it holds no offer, and otherwise leaves it
where it is. When the upgrade finds it, it records nothing, so at downgrade
time this revision cannot tell a table it made from one dataset made and
filled, and dropping it would delete offers this feature never kept. An
empty table holds nothing to lose, whoever made it, so it goes.
"""

import logging

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "dataset_transfer0001_requests"
down_revision = None
branch_labels = None
depends_on = None

TABLE = "dataset_transfer_request"

logger = logging.getLogger("alembic.runtime.migration")


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table(TABLE)


def _holds_offers() -> bool:
    query = sa.select(sa.literal(1)).select_from(sa.table(TABLE)).limit(1)
    return op.get_bind().execute(query).first() is not None


def upgrade():
    if _has_table():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("dataset_id", sa.Integer(), nullable=False),
        sa.Column("from_user_id", sa.Integer(), nullable=False),
        sa.Column("to_user_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "ACCEPTED",
                "DECLINED",
                "CANCELLED",
                name="datasettransferstatus",
            ),
            nullable=False,
        ),
        sa.Column("message", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["from_user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["to_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("dataset_id", "from_user_id", "to_user_id"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)


def downgrade():
    if not _has_table():
        return
    if _holds_offers():
        logger.warning(
            "dataset_transfer0001: %s holds transfer offers, which this "
            "revision may not have kept (dataset made the same table), so it "
            "is kept. Drop it by hand once they are no longer needed.",
            TABLE,
        )
        return
    # Its indexes go with it: MariaDB keeps the one of the foreign key to
    # datasets, and refuses to drop it on its own.
    op.drop_table(TABLE)
