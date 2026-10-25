"""TransferService against the test database (DL-17): what an offer keeps
and tells, how it is answered, and the rules around it.

- The same offer and the same answer whether or not the address or the id
  names an account that may sign in; a mail, with its signed link, only to
  one that does.
- One live offer per lineage, by its unique key, whoever makes one at once.
- Answers that lock the offer and read it again, so a stale one is refused.
- Offers that lapse, and a limit of offers per account and day.
"""

from datetime import timedelta

import pytest
import sqlalchemy as sa
from splent_framework.db import db

from splent_io.splent_feature_dataset.errors import DatasetOwnershipError
from splent_io.splent_feature_dataset.models import DataSet
from splent_io.splent_feature_dataset_transfer.errors import (
    TooManyOffers,
    TransferError,
)
from splent_io.splent_feature_dataset_transfer.models import (
    CANCELLED_BY_SENDER,
    EXPIRED,
    DatasetTransferRequest,
    DatasetTransferStatus,
    utcnow,
)
from splent_io.splent_feature_dataset_transfer.services import TransferService

PENDING = DatasetTransferStatus.PENDING


@pytest.fixture
def hub(test_client, make_user, make_lineage, mails):
    """An owner with a lineage of two versions, an account to offer it to
    and a switched-off one, in a request, so the mails' links are built."""
    app = test_client.application
    with app.test_request_context("/"):
        owner = make_user("ada@example.com")
        recipient = make_user("bob@example.org")
        make_user("gone@example.org", active=False)
        lineage = make_lineage(owner, versions=2)
        yield owner, recipient, lineage


def _owner_of(dataset_id) -> int:
    db.session.expire_all()
    return db.session.get(DataSet, dataset_id).user_id


# ── Offering ─────────────────────────────────────────────────────────────────


def test_an_offer_moves_nothing_and_mails_its_recipient_a_signed_link(hub, mails):
    owner, recipient, (v1, v2) = hub

    transfer = TransferService().offer(
        v1, owner, email="Bob@Example.org ", message="please take it"
    )

    assert transfer.status is PENDING
    assert transfer.to_user_id == recipient.id
    assert transfer.to_address == "bob@example.org"
    assert transfer.pending_key == f"lineage:{v1.id}"
    assert transfer.expires_at - transfer.created_at == timedelta(days=14)
    assert (_owner_of(v1.id), _owner_of(v2.id)) == (owner.id, owner.id)
    ((to, subject, body, options),) = mails
    assert to == "bob@example.org"
    assert subject == "A dataset on Model Archive has been offered to you"
    assert "please take it" in body and "/transfers/offers/" in body
    # A link with a token: mail is left to treat it so, and send it once.
    assert "sensitive" not in options


@pytest.mark.parametrize("address", ["nobody@example.org", "gone@example.org"])
def test_an_offer_to_an_address_without_an_account_answers_the_same(
    hub, mails, address
):
    owner, _recipient, (v1, _v2) = hub
    real = TransferService().offer(v1, owner, email="bob@example.org")
    TransferService().cancel(real, owner)
    mails.clear()

    blind = TransferService().offer(v1, owner, email=address)

    assert blind.status is PENDING and blind.to_user_id is None
    assert blind.to_user_id_seen_by(owner.id) is None
    assert real.to_user_id_seen_by(owner.id) is None
    assert blind.expires_at is not None and blind.pending_key is not None
    assert mails == []


def test_an_offer_to_an_id_without_an_account_answers_with_that_id(hub, mails):
    owner, recipient, (v1, _v2) = hub

    blind = TransferService().offer(v1, owner, user_id=987654)

    assert (blind.to_user_id, blind.to_named_id) == (None, 987654)
    assert blind.to_user_id_seen_by(owner.id) == 987654
    assert mails == []


def test_nobody_accepts_an_offer_that_reached_no_account(hub):
    owner, recipient, (v1, _v2) = hub
    blind = TransferService().offer(v1, owner, email="nobody@example.org")

    with pytest.raises(
        TransferError, match="Only the account the dataset was offered to"
    ):
        TransferService().accept(blind, recipient)

    assert _owner_of(v1.id) == owner.id


def test_an_offer_to_its_own_owner_or_to_nobody_is_refused(hub):
    owner, _recipient, (v1, _v2) = hub

    with pytest.raises(TransferError, match="already belongs to that account"):
        TransferService().offer(v1, owner, email="ADA@example.com")
    with pytest.raises(TransferError, match="already belongs to that account"):
        TransferService().offer(v1, owner, user_id=owner.id)
    with pytest.raises(TransferError, match="A target account is required"):
        TransferService().offer(v1, owner, email="  ")
    for impossible in (0, -1, 2**31):
        with pytest.raises(TransferError, match="user_id must be an integer"):
            TransferService().offer(v1, owner, user_id=impossible)


def test_a_lineage_split_across_accounts_is_not_offered(hub):
    owner, recipient, (v1, v2) = hub
    v1.user_id = recipient.id
    db.session.commit()

    with pytest.raises(DatasetOwnershipError, match="split across several accounts"):
        TransferService().offer(v2, owner, email="nobody@example.org")


# ── One live offer per lineage ───────────────────────────────────────────────


def test_a_second_offer_of_the_lineage_waits_for_the_first(hub):
    owner, _recipient, (v1, v2) = hub
    first = TransferService().offer(v1, owner, email="bob@example.org")

    with pytest.raises(
        TransferError, match=rf"already pending \(transfer {first.id}\)"
    ):
        # Any version blocks the next offer: the lineage travels whole.
        TransferService().offer(v2, owner, email="nobody@example.org")

    TransferService().cancel(first, owner)
    assert TransferService().offer(v2, owner, email="nobody@example.org").is_pending()


def test_two_offers_at_once_leave_one_by_the_key(hub, monkeypatch):
    """The check finds nothing for both, as two requests at once would, and
    the unique key refuses the second."""
    owner, _recipient, (v1, _v2) = hub
    first = TransferService().offer(v1, owner, email="bob@example.org")
    service = TransferService()
    original = service.repository.pending_for
    asked = []

    def pending_for(root):
        # Nothing the first time, as a check made before the other request
        # committed; what there is afterwards.
        asked.append(root)
        return None if len(asked) == 1 else original(root)

    monkeypatch.setattr(service.repository, "pending_for", pending_for)

    with pytest.raises(
        TransferError, match=rf"already pending \(transfer {first.id}\)"
    ):
        service.offer(v1, owner, email="nobody@example.org")

    assert DatasetTransferRequest.query.filter_by(status=PENDING).count() == 1


# ── Answering ────────────────────────────────────────────────────────────────


def test_accepting_moves_the_whole_lineage_and_tells_the_sender(hub, mails):
    owner, recipient, (v1, v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    mails.clear()

    lineage = TransferService().accept(transfer, recipient)

    assert [version.id for version in lineage] == [v1.id, v2.id]
    assert (_owner_of(v1.id), _owner_of(v2.id)) == (recipient.id, recipient.id)
    assert transfer.status is DatasetTransferStatus.ACCEPTED
    assert transfer.resolved_at is not None and transfer.pending_key is None
    assert transfer.to_user_id_seen_by(owner.id) == recipient.id
    ((to, subject, body, options),) = mails
    assert to == "ada@example.com"
    assert subject == "Your dataset transfer on Model Archive was accepted"
    assert body.startswith('bob@example.org accepted the transfer of "Some models"')
    assert options == {"sensitive": False}


def test_declining_leaves_the_dataset_where_it_was(hub, mails):
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, user_id=recipient.id)

    TransferService().decline(transfer, recipient)

    assert transfer.status is DatasetTransferStatus.DECLINED
    assert _owner_of(v1.id) == owner.id
    assert mails[-1][2].startswith(f"Account {recipient.id} declined the transfer")
    with pytest.raises(TransferError, match="already declined"):
        TransferService().accept(transfer, recipient)


def test_a_withdrawn_offer_can_no_longer_be_accepted(hub):
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")

    TransferService().cancel(transfer, owner)

    assert transfer.status is DatasetTransferStatus.CANCELLED
    assert transfer.cancel_reason == CANCELLED_BY_SENDER
    with pytest.raises(TransferError, match="already cancelled"):
        TransferService().accept(transfer, recipient)
    assert _owner_of(v1.id) == owner.id


def test_only_its_parties_answer_an_offer(hub, make_user):
    owner, recipient, (v1, _v2) = hub
    stranger = make_user("eve@example.org")
    transfer = TransferService().offer(v1, owner, email="bob@example.org")

    for answer, who in (("accept", stranger), ("decline", owner)):
        with pytest.raises(
            TransferError, match="Only the account the dataset was offered to"
        ):
            getattr(TransferService(), answer)(transfer, who)
    with pytest.raises(
        TransferError, match="Only the account that offered the dataset"
    ):
        TransferService().cancel(transfer, recipient)

    assert TransferService().get(transfer.id).is_pending()


def test_an_answer_reads_the_offer_again_under_its_lock(hub):
    """A cancellation committed by another request while this one held an
    old copy of the offer: the acceptance locks the row, reads it again, and
    is refused, and the lineage stays (A10-09)."""
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    with db.engine.begin() as other:
        other.execute(
            sa.text(
                "UPDATE dataset_transfer_request SET status = 'CANCELLED', "
                "pending_key = NULL WHERE id = :id"
            ),
            {"id": transfer.id},
        )

    with pytest.raises(TransferError, match="already cancelled"):
        TransferService().accept(transfer, recipient)

    assert _owner_of(v1.id) == owner.id


def test_an_acceptance_locks_the_offer_and_the_lineage(hub):
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    statements = []

    def _seen(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    sa.event.listen(db.engine, "before_cursor_execute", _seen)
    try:
        TransferService().accept(transfer, recipient)
    finally:
        sa.event.remove(db.engine, "before_cursor_execute", _seen)

    locked = [s for s in statements if s.endswith("FOR UPDATE")]
    assert any("FROM dataset_transfer_request" in s for s in locked)
    assert any("FROM datasets" in s for s in locked)


def test_an_offer_of_a_dataset_that_changed_owner_is_refused(hub, make_user):
    owner, recipient, (v1, v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    other = make_user("carol@example.org")
    for version in (v1, v2):
        version.user_id = other.id
    db.session.commit()

    with pytest.raises(TransferError, match="changed owner after the offer"):
        TransferService().accept(transfer, recipient)

    assert _owner_of(v1.id) == other.id


# ── Lapsing ──────────────────────────────────────────────────────────────────


def _lapse(transfer):
    transfer.expires_at = utcnow() - timedelta(minutes=1)
    db.session.commit()


def test_a_lapsed_offer_is_refused_and_frees_its_lineage(hub):
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    _lapse(transfer)

    with pytest.raises(TransferError, match="lapsed on"):
        TransferService().accept(transfer, recipient)

    assert transfer.status is DatasetTransferStatus.CANCELLED
    assert transfer.cancel_reason == EXPIRED
    assert transfer.resolved_at == transfer.expires_at
    assert _owner_of(v1.id) == owner.id
    assert TransferService().offer(v1, owner, email="bob@example.org").is_pending()


def test_a_listing_and_a_new_offer_settle_what_lapsed(hub, make_lineage):
    owner, recipient, (v1, _v2) = hub
    transfer = TransferService().offer(v1, owner, email="bob@example.org")
    _lapse(transfer)

    assert TransferService().waiting_for(recipient) == 0
    listed = TransferService().involving(recipient.id, "pending")

    assert listed == []
    assert transfer.cancel_reason == EXPIRED

    other = TransferService().offer(v1, owner, email="bob@example.org")
    (second,) = make_lineage(owner, title="Other models")
    _lapse(other)
    TransferService().offer(second, owner, email="nobody@example.org")
    assert other.status is DatasetTransferStatus.CANCELLED


def test_an_unknown_status_is_refused_by_name(hub):
    owner, _recipient, _lineage = hub

    with pytest.raises(
        TransferError, match="Use one of: pending, accepted, declined, cancelled"
    ):
        TransferService().involving(owner.id, "lost")


# ── Offers a day ─────────────────────────────────────────────────────────────


def test_an_account_makes_so_many_offers_a_day(
    hub, make_lineage, test_app, monkeypatch
):
    owner, _recipient, (v1, _v2) = hub
    monkeypatch.setitem(test_app.config, "DATASET_TRANSFER_MAX_OFFERS_PER_DAY", 2)
    (second,) = make_lineage(owner, title="Other models")
    (third,) = make_lineage(owner, title="More models")

    # Whether or not they reach an account, and whatever became of them.
    first = TransferService().offer(v1, owner, email="nobody@example.org")
    TransferService().cancel(first, owner)
    TransferService().offer(second, owner, email="bob@example.org")
    with pytest.raises(TooManyOffers) as refused:
        TransferService().offer(third, owner, email="bob@example.org")

    assert refused.value.limit == 2
    assert 0 < refused.value.retry_after <= 86400

    monkeypatch.setitem(test_app.config, "DATASET_TRANSFER_MAX_OFFERS_PER_DAY", 0)
    assert TransferService().offer(third, owner, email="bob@example.org").is_pending()
