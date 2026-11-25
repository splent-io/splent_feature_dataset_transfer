"""What dataset_transfer keeps: an offer of a dataset lineage to another
account (DL-17).

Ownership never moves without the receiving account saying yes. A dataset
carries a permanent DOI and shows up in its owner's public listings, so
pushing one onto somebody unannounced would let anyone plant a record
under a name that cannot refuse it. The offer waits here until the
recipient accepts or declines, the sender cancels, or it lapses.

The table is the one dataset kept up to 0.13.0 (dataset_transfer_request),
taken over with its rows and its ids, which mails and API answers already
sent carry. What DL-17 adds:

- ``to_address`` and ``to_named_id``, the account as the sender named it,
  an address or an id. An offer to an address or an id with no account
  that may sign in behind it is kept all the same, with no ``to_user_id``,
  and nobody can accept it: the sender is answered alike either way, and
  the offer lapses as any other does.
- ``expires_at``, when it lapses: cancelled, with ``cancel_reason``
  expired, the moment anything reads it past then.
- ``cancel_reason``: sender, expired, or migration, the offers a migration
  from an older hub cancelled (D13 b) (and duplicate, see DUPLICATE).
- ``pending_key``, ``lineage:<root id>`` while it is pending and empty once
  it is not: the unique key that keeps a lineage to one live offer,
  whoever makes one at the same time.
"""

from datetime import datetime, timezone
from enum import Enum

from flask_babel import lazy_gettext as _l
from sqlalchemy import Enum as SQLAlchemyEnum

from splent_framework.db import db


def utcnow() -> datetime:
    """Now, in UTC, without the zone, the way the DateTime columns keep it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DatasetTransferStatus(Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    CANCELLED = "cancelled"


#: Why an offer was cancelled.
CANCELLED_BY_SENDER = "sender"
EXPIRED = "expired"
MIGRATION = "migration"
# Another offer of the same lineage was waiting already: only check-then-act
# could make two (A10-09), and dataset_transfer0002 keeps the oldest.
DUPLICATE = "duplicate"

#: Each status as a refusal names it ("already declined"): its value in
#: English, as API v1 has always said it.
STATUS_WORDS = {
    DatasetTransferStatus.PENDING: _l("pending"),
    DatasetTransferStatus.ACCEPTED: _l("accepted"),
    DatasetTransferStatus.DECLINED: _l("declined"),
    DatasetTransferStatus.CANCELLED: _l("cancelled"),
}

#: What the pages call each status.
STATUS_LABELS = {
    DatasetTransferStatus.PENDING: _l("Waiting for an answer"),
    DatasetTransferStatus.ACCEPTED: _l("Accepted"),
    DatasetTransferStatus.DECLINED: _l("Declined"),
    DatasetTransferStatus.CANCELLED: _l("Cancelled"),
}
CANCEL_LABELS = {
    CANCELLED_BY_SENDER: _l("Withdrawn"),
    EXPIRED: _l("Lapsed"),
    MIGRATION: _l("Cancelled by the move to a new version of the site"),
    DUPLICATE: _l("Cancelled: another offer of the dataset was waiting"),
}

#: The longest note a sender writes, as 2.12 kept it.
MESSAGE_LENGTH = 500
#: The longest address, auth's.
ADDRESS_LENGTH = 256


class DatasetTransferRequest(db.Model):
    __tablename__ = "dataset_transfer_request"
    __table_args__ = (
        db.UniqueConstraint(
            "pending_key", name="uq_dataset_transfer_request_pending_key"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    # ON DELETE CASCADE: an offer is meaningless without the dataset it offers.
    # Without it the constraint blocked every deletion of a dataset that had
    # ever been offered, including the admin cleanup command, with a bare
    # foreign key error and no way to proceed.
    dataset_id = db.Column(
        db.Integer,
        db.ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False, index=True
    )
    # The account that can answer it; None when what the sender named is no
    # account that may sign in.
    to_user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=True, index=True
    )
    status = db.Column(
        SQLAlchemyEnum(DatasetTransferStatus),
        nullable=False,
        default=DatasetTransferStatus.PENDING,
    )
    message = db.Column(db.String(MESSAGE_LENGTH))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime)

    # The account as the sender named it: an address, as they wrote it in
    # small letters, or an id. Neither for an offer made before DL-17.
    to_address = db.Column(db.String(ADDRESS_LENGTH), nullable=True)
    to_named_id = db.Column(db.Integer, nullable=True)
    # None for an offer made before DL-17, which never lapsed (and none of
    # them is pending: D13 b).
    expires_at = db.Column(db.DateTime, nullable=True)
    cancel_reason = db.Column(db.String(16), nullable=True)
    pending_key = db.Column(db.String(64), nullable=True)

    # No backrefs: dataset and auth do not know this feature exists.
    dataset = db.relationship("DataSet", foreign_keys=[dataset_id])
    from_user = db.relationship("User", foreign_keys=[from_user_id])
    to_user = db.relationship("User", foreign_keys=[to_user_id])

    @staticmethod
    def key_for(lineage_root_id: int) -> str:
        return f"lineage:{lineage_root_id}"

    def is_pending(self) -> bool:
        return self.status == DatasetTransferStatus.PENDING

    def is_answered(self) -> bool:
        """Whether the account it was offered to accepted or declined it."""
        return self.status in (
            DatasetTransferStatus.ACCEPTED,
            DatasetTransferStatus.DECLINED,
        )

    def has_lapsed(self, now=None) -> bool:
        """Pending, and past its expiry."""
        return (
            self.is_pending()
            and self.expires_at is not None
            and self.expires_at <= (now or utcnow())
        )

    def to_user_id_seen_by(self, user_id) -> int | None:
        """The account it was offered to, as ``user_id`` may know it.

        Its recipient knows its own id, and the sender learns it once the
        recipient answers. Until then the sender sees what they named, the
        id they gave or nothing for an address, so the answer to an offer
        never says whether an address has an account (DL-17). An offer made
        before DL-17 names its recipient as it always did.
        """
        if self.to_address is None and self.to_named_id is None:
            return self.to_user_id
        if self.is_answered() or (user_id is not None and user_id == self.to_user_id):
            return self.to_user_id
        return self.to_named_id

    def named_id(self) -> int | None:
        """The id of the account it was offered to, as its sender named
        it; None for an offer to an address."""
        if self.to_address:
            return None
        return self.to_named_id or self.to_user_id

    def status_label(self) -> str:
        """What the pages call its state, in the request's language."""
        if self.status == DatasetTransferStatus.CANCELLED and self.cancel_reason:
            return str(
                CANCEL_LABELS.get(self.cancel_reason, STATUS_LABELS[self.status])
            )
        return str(STATUS_LABELS[self.status])

    def __repr__(self):
        return f"DatasetTransferRequest<{self.id} dataset={self.dataset_id} status={self.status}>"
