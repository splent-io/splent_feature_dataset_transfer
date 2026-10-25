"""The mail of an offer goes through mail's MailService, once.

Its link is signed, and opens the offer to its recipient: mail takes a link
it is not told is harmless to carry a token, so it sends the mail at once,
by the process that holds it, keeps it in its outbox with the link cut, and
never sends it again (the decision on mails with token links: one send, no
retry). A server that fails that one attempt leaves the offer standing, in
the recipient's inbox, and the mail failed for good.
"""

import smtplib

import pytest
from splent_framework.db import db

from splent_io.splent_feature_dataset_transfer.services import TransferService


@pytest.fixture
def offer(test_client, smtp, make_user, make_lineage):
    """Make an offer of a new dataset to bob@example.org, in a request."""

    def _offer():
        with test_client.application.test_request_context("/"):
            owner = make_user("ada@example.com")
            make_user("bob@example.org")
            (dataset,) = make_lineage(owner)
            transfer = TransferService().offer(dataset, owner, email="bob@example.org")
            return transfer.id

    return _offer


def _outbox():
    from splent_io.splent_feature_mail.models import MailOutbox

    db.session.rollback()
    return MailOutbox.query.order_by(MailOutbox.id).all()


def test_the_link_reaches_its_reader_whole_and_is_kept_cut(test_app, offer, smtp):
    offer()

    (message,) = smtp.sent
    body = message.get_body(preferencelist=("plain",)).get_content()
    link = next(line for line in body.splitlines() if "/transfers/offers/" in line)
    with test_app.app_context():
        (row,) = _outbox()
        assert (row.state, row.attempts, row.retryable) == ("sent", 1, False)
        assert link not in row.body_text
        assert link.rsplit("/", 1)[-1] not in row.body_text


def test_a_link_that_could_not_go_is_not_sent_again(test_app, offer, smtp):
    from splent_io.splent_feature_mail import outbox
    from splent_io.splent_feature_dataset_transfer.models import (
        DatasetTransferRequest,
    )

    smtp.refusals = [smtplib.SMTPDataError(451, b"try again later")]

    transfer_id = offer()

    assert smtp.sent == []
    with test_app.app_context():
        (row,) = _outbox()
        assert (row.state, row.attempts, row.retryable) == ("failed", 1, False)
        assert outbox.requeue(row.id) is False
        assert db.session.get(DatasetTransferRequest, transfer_id).is_pending()
