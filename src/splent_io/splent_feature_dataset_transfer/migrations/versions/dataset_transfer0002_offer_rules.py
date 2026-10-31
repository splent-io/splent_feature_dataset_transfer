"""What DL-17 asks of an offer: who it was named to, when it lapses, why it
was cancelled, and one live offer per lineage

Revision ID: dataset_transfer0002_offer_rules
Revises: dataset_transfer0001_requests
Create Date: 2026-10-25 21:40:00.000000

- to_address and to_named_id: the account as its sender named it, an
  address or an id; to_user_id admits NULL, for an offer that reached no
  account that may sign in (the answer is the same either way).
- expires_at: when it lapses. An offer that is pending now gets the
  default window (DATASET_TRANSFER_EXPIRY_DAYS) from today, since none of
  them lapsed before; the others keep none.
- cancel_reason: sender, expired, migration (D13 b) or duplicate.
- pending_key, unique: lineage:<root id> while an offer is pending. Two
  pending offers of one lineage, which only check-then-act could make
  (A10-09), keep the oldest; the others are cancelled as duplicate.

The downgrade cannot keep an offer without an account: those, the ones
nobody could ever accept, go, and are counted in the log. Then the columns
go, and to_user_id is NOT NULL again.
"""

import logging
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "dataset_transfer0002_offer_rules"
down_revision = "dataset_transfer0001_requests"
branch_labels = None
depends_on = None

TABLE = "dataset_transfer_request"
UNIQUE = "uq_dataset_transfer_request_pending_key"
#: DATASET_TRANSFER_EXPIRY_DAYS's default, as it is today: a migration keeps its own
#: copy of the rule it applies.
EXPIRY_DAYS = 14

logger = logging.getLogger("alembic.runtime.migration")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def upgrade():
    op.add_column(TABLE, sa.Column("to_address", sa.String(length=256), nullable=True))
    op.add_column(TABLE, sa.Column("to_named_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("expires_at", sa.DateTime(), nullable=True))
    op.add_column(
        TABLE, sa.Column("cancel_reason", sa.String(length=16), nullable=True)
    )
    op.add_column(TABLE, sa.Column("pending_key", sa.String(length=64), nullable=True))
    op.alter_column(TABLE, "to_user_id", existing_type=sa.Integer(), nullable=True)

    bind = op.get_bind()
    now = _now()
    pending = bind.execute(
        sa.text(
            f"SELECT o.id, COALESCE(d.lineage_root_id, d.id) AS root FROM {TABLE} o "
            "JOIN datasets d ON d.id = o.dataset_id "
            "WHERE o.status = 'PENDING' ORDER BY o.created_at, o.id"
        )
    ).all()
    keyed = set()
    for offer_id, root in pending:
        if root in keyed:
            bind.execute(
                sa.text(
                    f"UPDATE {TABLE} SET status = 'CANCELLED', resolved_at = :now, "
                    "cancel_reason = 'duplicate' WHERE id = :id"
                ),
                {"now": now, "id": offer_id},
            )
            continue
        keyed.add(root)
        bind.execute(
            sa.text(
                f"UPDATE {TABLE} SET pending_key = :key, expires_at = :expires "
                "WHERE id = :id"
            ),
            {
                "key": f"lineage:{root}",
                "expires": now + timedelta(days=EXPIRY_DAYS),
                "id": offer_id,
            },
        )
    if len(pending) > len(keyed):
        logger.warning(
            "dataset_transfer0002: %s pending offers shared a lineage with an "
            "older one, and were cancelled as duplicate.",
            len(pending) - len(keyed),
        )
    op.create_unique_constraint(UNIQUE, TABLE, ["pending_key"])


def downgrade():
    bind = op.get_bind()
    gone = bind.execute(sa.text(f"DELETE FROM {TABLE} WHERE to_user_id IS NULL"))
    if gone.rowcount:
        logger.warning(
            "dataset_transfer0002: %s offers that reached no account went with "
            "the downgrade, which keeps an account on every offer.",
            gone.rowcount,
        )
    op.drop_constraint(UNIQUE, TABLE, type_="unique")
    op.alter_column(TABLE, "to_user_id", existing_type=sa.Integer(), nullable=False)
    for column in (
        "pending_key",
        "cancel_reason",
        "expires_at",
        "to_named_id",
        "to_address",
    ):
        op.drop_column(TABLE, column)
