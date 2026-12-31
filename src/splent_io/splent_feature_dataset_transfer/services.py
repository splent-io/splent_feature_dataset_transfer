"""The offers of a dataset lineage to another account (DL-17): TransferService.

Registered as TransferService, the name dataset gave it up to 0.13.0, which
dataset_api's routes of API v1 ask for as the pages here do.

- offer: the owner offers a lineage to an account, named by its address or
  by its id. Whether or not that names an account that may sign in, the
  offer is kept and the sender is answered alike, so no answer says which
  addresses have an account or which accounts are switched off (A08-10):
  an account is mailed a signed link to the offer, and an offer that
  reached nobody waits until it lapses, as an unanswered one does. An
  account makes DATASET_TRANSFER_MAX_OFFERS_PER_DAY a day at most,
  whatever became of them, so the hub's mail is nobody's to spam with.
- accept, decline and cancel lock the offer (SELECT ... FOR UPDATE) and
  read it again before they answer, so an acceptance and a cancellation at
  the same time end one way, never both (A08-23, A10-09). Accepting asks
  dataset's LineageService to move the lineage, locked as well, in the
  transaction that records the answer.
- An offer lapses DATASET_TRANSFER_EXPIRY_DAYS after it was made: whatever
  reads it past then (an answer, a listing, a new offer of its lineage)
  cancels it as expired first, and each new offer settles a few others
  that lapsed, so no cron is needed.
- A lineage has one live offer at most: the unique pending_key, which a
  second offer made at the same time runs into.

The mails are English, as the rest of the catalog's: their reader is not
the one whose request sends them. The one with the link to the offer
carries a signed token, so mail sends it once and never again from its
outbox; the answers to the sender carry no secret, and are retried.
"""

import logging
from datetime import timedelta

from flask import current_app
from flask_babel import lazy_gettext as _l
from itsdangerous import BadSignature
from sqlalchemy.exc import IntegrityError
from splent_framework.db import db
from splent_framework.keys import TOKENS, serializer
from splent_framework.services.service_locator import service_proxy
from splent_framework.urls import external_url_for

from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_dataset.authors import clean_text
from splent_io.splent_feature_dataset.fair_metadata import site_publisher
from splent_io.splent_feature_dataset.lineage import LineageService
from splent_io.splent_feature_dataset.models import DataSet
from splent_io.splent_feature_dataset.repositories import DataSetRepository
from splent_io.splent_feature_dataset_transfer.errors import (
    TooManyOffers,
    TransferError,
)
from splent_io.splent_feature_dataset_transfer.models import (
    CANCELLED_BY_SENDER,
    EXPIRED,
    MESSAGE_LENGTH,
    STATUS_WORDS,
    DatasetTransferRequest,
    DatasetTransferStatus,
    utcnow,
)
from splent_io.splent_feature_dataset_transfer.repositories import (
    DatasetTransferRequestRepository,
)

logger = logging.getLogger(__name__)

#: The salt of the links the offers are mailed with.
LINK_SALT = "dataset-transfer-offer"

#: Lapsed offers a new offer settles on its way, at most.
SWEEP = 50

#: The largest id an INT column holds.
MAX_ID = 2**31 - 1


def expiry_days() -> int:
    return current_app.config["DATASET_TRANSFER_EXPIRY_DAYS"]


def offers_per_day() -> int:
    return current_app.config["DATASET_TRANSFER_MAX_OFFERS_PER_DAY"]


class TransferService:
    """The offers of a lineage to another account (see the module doc)."""

    def __init__(self):
        self.repository = DatasetTransferRequestRepository()
        self.datasets = DataSetRepository()
        self.accounts = UserRepository()
        self.lineages = LineageService()

    @property
    def session(self):
        return db.session

    # ── Offering ─────────────────────────────────────────────────────────

    def offerable(self, dataset_id: int, user) -> DataSet | None:
        """The dataset ``dataset_id`` when ``user`` owns it and it is not
        withdrawn."""
        dataset = self.datasets.get_by_id(dataset_id)
        if dataset is None or dataset.user_id != user.id or dataset.is_withdrawn():
            return None
        return dataset

    def offer(
        self, dataset, sender, *, email=None, user_id=None, message=None
    ) -> DatasetTransferRequest:
        """Offer ``dataset``'s lineage to the account at ``email``, or to
        the one whose id is ``user_id``, pending its answer.

        Nothing moves here. The offer is kept, and the account told, when
        what the sender named is an account that may sign in; the offer and
        the answer are the same when it is not.
        """
        address = (email or "").strip().lower() if user_id is None else None
        if user_id is None and not address:
            raise TransferError(_l("A target account is required (user_id or email)."))
        if user_id is not None and not 0 < int(user_id) <= MAX_ID:
            # No account has it, and the column could not keep it.
            raise TransferError(_l("user_id must be an integer."))
        account = (
            self.accounts.get_by_id(int(user_id))
            if user_id is not None
            else self.accounts.find_by_email(address)
        )
        if account is not None and account.id == sender.id:
            raise TransferError(_l("The dataset already belongs to that account."))
        now = utcnow()
        self._check_limit(sender, now)

        for lapsed in self.repository.lapsed(now, SWEEP):
            self._lapse(lapsed)
        self.lineages.lock(dataset)
        self.lineages.check_owner_change(dataset, current_owner=sender)
        root = dataset.version_root().id
        live = self.repository.pending_for(root)
        if live is not None and live.has_lapsed(now):
            self._lapse(live)
            self.session.flush()
        elif live is not None:
            self.session.rollback()
            raise self._already_pending(live.id)

        recipient = account if account is not None and account.active else None
        transfer = DatasetTransferRequest(
            dataset_id=dataset.id,
            from_user_id=sender.id,
            to_user_id=recipient.id if recipient is not None else None,
            to_address=address,
            to_named_id=int(user_id) if user_id is not None else None,
            status=DatasetTransferStatus.PENDING,
            message=clean_text(message)[:MESSAGE_LENGTH] if message else None,
            created_at=now,
            expires_at=now + timedelta(days=expiry_days()),
            pending_key=DatasetTransferRequest.key_for(root),
        )
        self.session.add(transfer)
        try:
            self.session.commit()
        except IntegrityError:
            # Another offer of the lineage, made at the same time, won.
            self.session.rollback()
            live = self.repository.pending_for(root)
            raise self._already_pending(live.id if live else None)
        logger.info(
            "[TRANSFER] Offer %s of lineage %s from user %s (%s)",
            transfer.id,
            root,
            sender.id,
            "to an account" if recipient is not None else "to no account",
        )
        if recipient is not None:
            self._mail_offer(transfer, dataset, sender, recipient)
        return transfer

    def _check_limit(self, sender, now) -> None:
        limit = offers_per_day()
        if not limit:
            return
        since = now - timedelta(days=1)
        made = self.repository.made_since(sender.id, since)
        if made < limit:
            return
        oldest = self.repository.oldest_since(sender.id, since)
        wait = (oldest.created_at + timedelta(days=1) - now) if oldest else timedelta(0)
        raise TooManyOffers(limit, max(int(wait.total_seconds()), 1))

    @staticmethod
    def _already_pending(transfer_id) -> TransferError:
        if transfer_id is None:
            return TransferError(
                _l(
                    "A transfer of this dataset is already pending. Cancel it "
                    "before opening another one."
                )
            )
        return TransferError(
            _l(
                "A transfer of this dataset is already pending (transfer %(id)s). "
                "Cancel it before opening another one."
            ),
            id=transfer_id,
        )

    # ── Answering ────────────────────────────────────────────────────────

    def accept(self, transfer, recipient) -> list:
        """Accept a pending offer and move the whole lineage. Returns the
        lineage, oldest first."""
        transfer = self._answerable(transfer)
        if transfer.to_user_id != recipient.id:
            self.session.rollback()
            raise TransferError(
                _l("Only the account the dataset was offered to can accept it.")
            )
        dataset = transfer.dataset
        if dataset is None:
            self.session.rollback()
            raise TransferError(_l("The dataset offered no longer exists."))
        sender = transfer.from_user
        self.lineages.lock(dataset)
        if dataset.user_id != transfer.from_user_id:
            self.session.rollback()
            raise TransferError(
                _l("The dataset changed owner after the offer was made.")
            )

        lineage = self.lineages.change_owner(
            dataset, recipient, current_owner=sender, commit=False
        )
        self._close(transfer, DatasetTransferStatus.ACCEPTED)
        self.session.commit()
        self._mail_answer(transfer, dataset, sender, "accepted")
        return lineage

    def decline(self, transfer, recipient) -> DatasetTransferRequest:
        """Refuse a pending offer. Nothing changes owner."""
        transfer = self._answerable(transfer)
        if transfer.to_user_id != recipient.id:
            self.session.rollback()
            raise TransferError(
                _l("Only the account the dataset was offered to can decline it.")
            )
        self._close(transfer, DatasetTransferStatus.DECLINED)
        self.session.commit()
        self._mail_answer(transfer, transfer.dataset, transfer.from_user, "declined")
        return transfer

    def cancel(self, transfer, sender) -> DatasetTransferRequest:
        """Withdraw an offer that has not been answered yet."""
        transfer = self._answerable(transfer)
        if transfer.from_user_id != sender.id:
            self.session.rollback()
            raise TransferError(
                _l("Only the account that offered the dataset can cancel the transfer.")
            )
        self._close(transfer, DatasetTransferStatus.CANCELLED, CANCELLED_BY_SENDER)
        self.session.commit()
        return transfer

    def _answerable(self, transfer) -> DatasetTransferRequest:
        """``transfer`` locked and read again, when it is still pending.
        One that lapsed is cancelled as expired, and refused."""
        locked = self.repository.locked(transfer.id)
        if locked is None:
            self.session.rollback()
            raise TransferError(_l("This transfer no longer exists."))
        if locked.has_lapsed():
            self._lapse(locked)
            self.session.commit()
            raise TransferError(
                _l("This transfer lapsed on %(date)s, unanswered."),
                date=f"{locked.expires_at:%Y-%m-%d}",
            )
        if not locked.is_pending():
            self.session.rollback()
            raise TransferError(
                _l("This transfer is already %(status)s."),
                status=STATUS_WORDS[locked.status],
            )
        return locked

    @staticmethod
    def _close(transfer, status, reason=None) -> None:
        transfer.status = status
        transfer.cancel_reason = reason
        transfer.resolved_at = utcnow()
        transfer.pending_key = None

    def _lapse(self, transfer) -> None:
        """Cancel a pending offer past its expiry, as of when it lapsed."""
        self._close(transfer, DatasetTransferStatus.CANCELLED, EXPIRED)
        transfer.resolved_at = transfer.expires_at

    # ── Reading ──────────────────────────────────────────────────────────

    def get(self, transfer_id: int) -> DatasetTransferRequest | None:
        transfer = self.repository.get_by_id(transfer_id)
        if transfer is not None and transfer.has_lapsed():
            self._lapse(transfer)
            self.session.commit()
        return transfer

    def get_for(self, transfer_id: int, user) -> DatasetTransferRequest | None:
        """The offer ``transfer_id`` when ``user`` made or received it."""
        transfer = self.get(transfer_id)
        if transfer is None or user.id not in (
            transfer.from_user_id,
            transfer.to_user_id,
        ):
            return None
        return transfer

    def involving(self, user_id: int, status: str | None = None):
        """The offers an account made or received, newest first, those of
        one ``status`` when it is given."""
        parsed = None
        if status:
            try:
                parsed = DatasetTransferStatus(status)
            except ValueError:
                raise TransferError(
                    _l("Unknown transfer status. Use one of: %(statuses)s"),
                    statuses=", ".join(m.value for m in DatasetTransferStatus),
                )
        lapsed = [t for t in self.repository.involving(user_id) if t.has_lapsed()]
        for transfer in lapsed:
            self._lapse(transfer)
        if lapsed:
            self.session.commit()
        return self.repository.involving(user_id, parsed)

    def waiting_for(self, user) -> int:
        """How many offers wait for ``user``'s answer: the count on the
        menu's entry."""
        if user is None or getattr(user, "id", None) is None:
            return 0
        return self.repository.waiting_for(user.id, utcnow())

    def live_offer_of(self, dataset) -> DatasetTransferRequest | None:
        """The offer of ``dataset``'s lineage that waits for an answer."""
        transfer = self.repository.pending_for(dataset.version_root().id)
        if transfer is not None and transfer.has_lapsed():
            self._lapse(transfer)
            self.session.commit()
            return None
        return transfer

    # ── The link a recipient is mailed ───────────────────────────────────

    @staticmethod
    def _signer():
        return serializer(TOKENS, LINK_SALT)

    def link_to(self, transfer) -> str:
        """The signed address of the page of ``transfer`` its recipient is
        mailed. It names the offer and its recipient, and opens nothing by
        itself: the page answers its recipient alone, signed in."""
        token = self._signer().dumps({"offer": transfer.id, "to": transfer.to_user_id})
        return external_url_for("dataset_transfer.offer_page", token=token)

    def from_link(self, token: str, user) -> DatasetTransferRequest | None:
        """The offer a link names, when it is genuine, younger than any
        offer lives, and ``user`` the account it was mailed to."""
        try:
            payload = self._signer().loads(token, max_age=expiry_days() * 86400 + 86400)
        except BadSignature:
            return None
        if not isinstance(payload, dict) or payload.get("to") != getattr(
            user, "id", None
        ):
            return None
        transfer = self.get(payload.get("offer"))
        if transfer is None or transfer.to_user_id != user.id:
            return None
        return transfer

    # ── Mails ────────────────────────────────────────────────────────────

    def _mail_offer(self, transfer, dataset, sender, recipient) -> None:
        """Tell the recipient a dataset waits for their answer, with the
        link to it. Best effort: the offer stands, and waits in their inbox,
        whether or not the mail goes."""
        try:
            link = self.link_to(transfer)
        except RuntimeError:
            # No request, and no SERVER_NAME to build the link from.
            logger.warning("[TRANSFER] No link to offer %s could be built", transfer.id)
            return
        site = site_publisher().name
        note = f"\n\nTheir note: {transfer.message}" if transfer.message else ""
        body = (
            f'{sender.email} offers you the dataset "{dataset.ds_meta_data.title}" '
            f"on {site}, with every version of it.{note}\n\n"
            "Nothing has changed yet. To accept or decline it, sign in to "
            f"{site} as {recipient.email} and open this link:\n\n"
            f"{link}\n\n"
            f"The offer lapses on {transfer.expires_at:%Y-%m-%d} if nobody answers "
            "it. If you were not expecting it, leave it: the dataset stays with "
            "its owner."
        )
        # Its link carries a token: mail sends it once, at once, and keeps it
        # cut (sensitive left to its default).
        _send(recipient.email, f"A dataset on {site} has been offered to you", body)

    def _mail_answer(self, transfer, dataset, sender, outcome) -> None:
        """Tell the sender how the recipient answered, naming the recipient
        as the sender did."""
        if sender is None:
            return
        title = (
            dataset.ds_meta_data.title
            if dataset is not None
            else f"dataset {transfer.dataset_id}"
        )
        who = transfer.to_address or f"Account {transfer.named_id()}"
        then = (
            "The dataset and its versions are theirs now."
            if outcome == "accepted"
            else "The dataset stays yours."
        )
        body = f'{who} {outcome} the transfer of "{title}" (transfer {transfer.id}). {then}'
        _send(
            sender.email,
            f"Your dataset transfer on {site_publisher().name} was {outcome}",
            body,
            sensitive=False,
        )

    # ── An account that goes ─────────────────────────────────────────────

    @staticmethod
    def forget_account(session, user_id: int) -> int:
        """Delete the offers ``user_id`` made or received, through
        ``session`` (auth's user-deleting). Returns how many."""
        count = 0
        for offer in DatasetTransferRequestRepository.involving_in(session, user_id):
            session.delete(offer)
            count += 1
        return count


def _send(address, subject: str, body: str, **options) -> None:
    if not address:
        return
    try:
        service_proxy("MailService").send(address, subject, body, **options)
    except Exception as exc:  # noqa: BLE001 - a mail is not part of the transaction
        logger.warning("[TRANSFER] Could not mail %s: %s", address, exc)
