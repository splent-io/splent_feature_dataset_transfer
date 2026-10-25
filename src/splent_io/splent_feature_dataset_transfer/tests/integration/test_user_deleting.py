"""An account that goes takes the offers it made or received with it, in the
transaction of its deletion (auth's user-deleting). The published dataset
offered to it stays; its own draft goes, as dataset decides."""

from splent_framework.db import db

from splent_io.splent_feature_auth.models import User
from splent_io.splent_feature_auth.services import AuthenticationService
from splent_io.splent_feature_dataset.models import DataSet
from splent_io.splent_feature_dataset_transfer.models import DatasetTransferRequest
from splent_io.splent_feature_dataset_transfer.services import TransferService


def test_the_offers_of_an_account_go_with_it(
    test_client, make_user, make_lineage, mails
):
    with test_client.application.test_request_context("/"):
        owner = make_user("ada@example.com")
        leaving = make_user("leaving@example.org")
        (kept,) = make_lineage(owner)
        (theirs,) = make_lineage(leaving, title="Their models", published=False)
        TransferService().offer(kept, owner, email="leaving@example.org")
        TransferService().offer(theirs, leaving, email="ada@example.com")
        leaving_id = leaving.id

        AuthenticationService().delete_account(leaving)

        db.session.expire_all()
        assert db.session.get(User, leaving_id) is None
        assert DatasetTransferRequest.query.count() == 0
        assert db.session.get(DataSet, kept.id) is not None
