from datetime import datetime

from splent_framework.repositories.BaseRepository import BaseRepository
from sqlalchemy import or_

from splent_io.splent_feature_dataset_transfer.models import (
    DatasetTransferRequest,
    DatasetTransferStatus,
)


class DatasetTransferRequestRepository(BaseRepository):
    def __init__(self):
        super().__init__(DatasetTransferRequest)

    def locked(self, transfer_id: int) -> DatasetTransferRequest | None:
        """The offer read again and locked (SELECT ... FOR UPDATE) until the
        transaction ends, so two answers to it never both go through."""
        return (
            self.model.query.filter_by(id=transfer_id)
            .populate_existing()
            .with_for_update()
            .first()
        )

    def pending_for(self, lineage_root_id: int) -> DatasetTransferRequest | None:
        """The live offer of a lineage, by its key."""
        return self.model.query.filter_by(
            pending_key=DatasetTransferRequest.key_for(lineage_root_id)
        ).first()

    def involving(
        self, user_id: int, status: DatasetTransferStatus | None = None
    ) -> list[DatasetTransferRequest]:
        """The offers an account made or received, newest first."""
        query = self.model.query.filter(
            or_(self.model.from_user_id == user_id, self.model.to_user_id == user_id)
        )
        if status is not None:
            query = query.filter(self.model.status == status)
        return query.order_by(self.model.id.desc()).all()

    def waiting_for(self, user_id: int, now: datetime) -> int:
        """How many offers wait for ``user_id``'s answer."""
        return self.model.query.filter(
            self.model.to_user_id == user_id,
            self.model.status == DatasetTransferStatus.PENDING,
            or_(self.model.expires_at.is_(None), self.model.expires_at > now),
        ).count()

    def made_since(self, user_id: int, since: datetime) -> int:
        """How many offers ``user_id`` made since then, whatever became of
        them."""
        return self.model.query.filter(
            self.model.from_user_id == user_id, self.model.created_at >= since
        ).count()

    def oldest_since(
        self, user_id: int, since: datetime
    ) -> DatasetTransferRequest | None:
        """The first offer ``user_id`` made since then."""
        return (
            self.model.query.filter(
                self.model.from_user_id == user_id, self.model.created_at >= since
            )
            .order_by(self.model.created_at)
            .first()
        )

    @staticmethod
    def involving_in(session, user_id: int):
        """The query of the offers an account made or received, through the
        ``session`` that deletes it."""
        return session.query(DatasetTransferRequest).filter(
            (DatasetTransferRequest.from_user_id == user_id)
            | (DatasetTransferRequest.to_user_id == user_id)
        )

    def lapsed(self, now: datetime, limit: int) -> list[DatasetTransferRequest]:
        """Pending offers past their expiry, at most ``limit`` of them."""
        return (
            self.model.query.filter(
                self.model.status == DatasetTransferStatus.PENDING,
                self.model.expires_at <= now,
            )
            .order_by(self.model.expires_at)
            .limit(limit)
            .all()
        )
