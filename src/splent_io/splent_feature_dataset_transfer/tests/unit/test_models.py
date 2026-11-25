"""What an offer says of itself: whom it names to whom (DL-17), whether it
lapsed, and its state for the pages."""

from datetime import datetime, timedelta

from flask_babel import force_locale

from splent_io.splent_feature_dataset_transfer.models import (
    CANCELLED_BY_SENDER,
    EXPIRED,
    MIGRATION,
    DatasetTransferRequest,
    DatasetTransferStatus,
)

SENDER, RECIPIENT, STRANGER = 1, 2, 3


def _offer(**columns):
    values = {
        "from_user_id": SENDER,
        "to_user_id": RECIPIENT,
        "status": DatasetTransferStatus.PENDING,
    }
    values.update(columns)
    return DatasetTransferRequest(**values)


def test_an_offer_to_an_address_names_nobody_to_its_sender_until_answered():
    real = _offer(to_address="bob@example.org")
    blind = _offer(to_address="nobody@example.org", to_user_id=None)

    assert real.to_user_id_seen_by(SENDER) is None
    assert blind.to_user_id_seen_by(SENDER) is None
    assert real.to_user_id_seen_by(RECIPIENT) == RECIPIENT

    real.status = DatasetTransferStatus.DECLINED
    assert real.to_user_id_seen_by(SENDER) == RECIPIENT


def test_an_offer_to_an_id_names_that_id_whether_or_not_it_is_an_account():
    real = _offer(to_named_id=RECIPIENT)
    blind = _offer(to_named_id=99, to_user_id=None)

    assert real.to_user_id_seen_by(SENDER) == RECIPIENT
    assert blind.to_user_id_seen_by(SENDER) == 99
    assert blind.named_id() == 99


def test_an_offer_made_before_dl17_names_its_recipient_as_it_did():
    legacy = _offer(status=DatasetTransferStatus.CANCELLED)

    assert legacy.to_user_id_seen_by(SENDER) == RECIPIENT
    assert legacy.to_user_id_seen_by(STRANGER) == RECIPIENT
    assert legacy.named_id() == RECIPIENT


def test_an_offer_lapses_once_its_expiry_passes():
    now = datetime(2026, 10, 25, 12, 0)
    offer = _offer(expires_at=now)

    assert offer.has_lapsed(now)
    assert not offer.has_lapsed(now - timedelta(seconds=1))
    assert not _offer(expires_at=None).has_lapsed(now)
    offer.status = DatasetTransferStatus.CANCELLED
    assert not offer.has_lapsed(now)


def test_the_key_names_the_lineage():
    assert DatasetTransferRequest.key_for(12) == "lineage:12"


def test_a_cancelled_offer_says_why(test_app):
    cancelled = DatasetTransferStatus.CANCELLED
    with test_app.test_request_context("/"):
        with force_locale("en"):
            assert _offer().status_label() == "Waiting for an answer"
            assert _offer(status=cancelled).status_label() == "Cancelled"
            labels = [
                _offer(status=cancelled, cancel_reason=reason).status_label()
                for reason in (CANCELLED_BY_SENDER, EXPIRED, MIGRATION)
            ]
            assert labels == [
                "Withdrawn",
                "Lapsed",
                "Cancelled by the move to a new version of the site",
            ]
        with force_locale("es"):
            assert (
                _offer(status=cancelled, cancel_reason=EXPIRED).status_label()
                == "Caducada"
            )
