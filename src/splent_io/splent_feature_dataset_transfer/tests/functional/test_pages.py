"""The offers on the web (DL-17): the offer from a dataset's page, the
inbox in the account area, and the page a mailed link opens."""

import re

import pytest
from splent_framework.db import db

from splent_io.splent_feature_dataset.models import DataSet
from splent_io.splent_feature_dataset_transfer.models import DatasetTransferRequest


@pytest.fixture
def accounts(test_client, make_user, make_lineage, mails):
    """ada owns a lineage of two versions; bob and eve have accounts. The
    ids of the accounts, and of the versions."""
    with test_client.application.app_context():
        ada = make_user("ada@example.com")
        bob = make_user("bob@example.org")
        eve = make_user("eve@example.org")
        lineage = make_lineage(ada, versions=2)
        return {
            "ada": ada.id,
            "bob": bob.id,
            "eve": eve.id,
            "versions": [dataset.id for dataset in lineage],
            "landing": lineage[0].landing_path(),
        }


def _text(response) -> str:
    return response.data.decode()


def _page(test_client, path) -> str:
    return _text(test_client.get(path, follow_redirects=True))


def _flash(response) -> str:
    found = re.search(r'class="alert alert-\w+[^"]*"[^>]*>([^<]*)<', _text(response))
    return found.group(1).strip() if found else ""


def _offer(test_client, accounts, address, message=""):
    return test_client.post(
        f"/datasets/{accounts['versions'][0]}/transfer",
        data={"email": address, "message": message},
        follow_redirects=True,
    )


def _owner(dataset_id) -> int:
    db.session.expire_all()
    return db.session.get(DataSet, dataset_id).user_id


def test_the_pages_are_for_signed_in_accounts(test_client, accounts):
    for path in ("/transfers", f"/datasets/{accounts['versions'][0]}/transfer"):
        response = test_client.get(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_its_owner_alone_offers_a_dataset(test_client, accounts, login):
    login("eve@example.org")
    assert (
        test_client.get(f"/datasets/{accounts['versions'][0]}/transfer").status_code
        == 404
    )
    assert "Offer to another account" not in _page(test_client, accounts["landing"])

    login("ada@example.com")
    form = test_client.get(f"/datasets/{accounts['versions'][0]}/transfer")
    assert form.status_code == 200
    assert "takes the 2 versions of the dataset together" in _text(form)
    assert "Offer to another account" in _page(test_client, accounts["landing"])


def test_the_offer_says_the_same_whether_or_not_the_address_has_an_account(
    test_client, accounts, login, mails
):
    login("ada@example.com")

    real = _offer(test_client, accounts, "bob@example.org", "yours")
    with test_client.application.app_context():
        transfer_id = DatasetTransferRequest.query.one().id
    cancelled = test_client.post(
        f"/transfers/{transfer_id}/cancel", follow_redirects=True
    )
    assert "Withdrawn" in _flash(cancelled)
    blind = _offer(test_client, accounts, "nobody@example.org", "yours")

    assert real.request.path == blind.request.path == "/transfers"
    assert _flash(real).replace("bob@example.org", "@") == _flash(blind).replace(
        "nobody@example.org", "@"
    )
    assert "If bob@example.org is an account of Model Archive" in _flash(real)
    assert [to for to, *_ in mails] == ["bob@example.org"]


def test_the_dataset_page_names_the_live_offer_and_withdraws_it(
    test_client, accounts, login
):
    login("ada@example.com")
    _offer(test_client, accounts, "bob@example.org")

    page = _page(test_client, accounts["landing"])

    assert "Offered to bob@example.org" in page and "Withdraw the offer" in page
    again = test_client.get(f"/datasets/{accounts['versions'][1]}/transfer")
    assert "waits for an answer" in _text(again)


def test_the_recipient_accepts_from_the_inbox(test_client, accounts, login):
    login("ada@example.com")
    _offer(test_client, accounts, "bob@example.org", "please take it")

    login("bob@example.org")
    inbox = _text(test_client.get("/transfers"))
    assert "Waiting for your answer" in inbox and "please take it" in inbox
    with test_client.application.app_context():
        (transfer,) = DatasetTransferRequest.query.all()
        transfer_id = transfer.id

    accepted = test_client.post(
        f"/transfers/{transfer_id}/accept",
        data={"next": "/transfers"},
        follow_redirects=True,
    )

    assert "the dataset and its versions are yours now" in _flash(accepted)
    with test_client.application.app_context():
        assert {_owner(v) for v in accounts["versions"]} == {accounts["bob"]}


def test_nobody_else_answers_an_offer(test_client, accounts, login):
    login("ada@example.com")
    _offer(test_client, accounts, "bob@example.org")
    with test_client.application.app_context():
        transfer_id = DatasetTransferRequest.query.one().id

    login("eve@example.org")
    for answer in ("accept", "decline", "cancel"):
        assert (
            test_client.post(f"/transfers/{transfer_id}/{answer}", data={}).status_code
            == 404
        )

    login("bob@example.org")
    refused = test_client.post(
        f"/transfers/{transfer_id}/cancel", data={}, follow_redirects=True
    )
    assert "Only the account that offered the dataset" in _flash(refused)


def test_the_mailed_link_opens_the_offer_to_its_recipient_alone(
    test_client, accounts, login, mails
):
    login("ada@example.com")
    _offer(test_client, accounts, "bob@example.org")
    ((_to, _subject, body, _options),) = mails
    path = re.search(r"https?://[^/\s]+(/transfers/offers/\S+)", body).group(1)

    login("eve@example.org")
    assert test_client.get(path).status_code == 404

    login("bob@example.org")
    page = test_client.get(path)
    assert page.status_code == 200
    assert "A dataset offered to you" in _text(page) and "Accept" in _text(page)
    assert page.headers["Referrer-Policy"] == "no-referrer"
    assert "no-store" in page.headers["Cache-Control"]
    assert test_client.get(path[:-3] + "xyz").status_code == 404


def test_the_menu_counts_what_waits_for_an_answer(test_client, accounts, login):
    from flask_login import login_user
    from splent_framework.nav.menu_registry import get_menu_items

    from splent_io.splent_feature_auth.models import User
    from splent_io.splent_feature_dataset_transfer import _waiting

    login("ada@example.com")
    _offer(test_client, accounts, "bob@example.org")

    (entry,) = [item for item in get_menu_items() if item.key == "dataset_transfers"]
    assert (entry.section, entry.endpoint) == ("account", "dataset_transfer.inbox")
    with test_client.application.test_request_context("/"):
        login_user(db.session.get(User, accounts["bob"]))
        assert _waiting() == 1
        login_user(db.session.get(User, accounts["ada"]))
        assert _waiting() == 0


def test_the_inbox_reads_in_spanish(test_client, accounts, login, monkeypatch):
    monkeypatch.setitem(
        test_client.application.config, "BABEL_SUPPORTED_LOCALES", ["en", "es"]
    )
    login("bob@example.org")
    with test_client.session_transaction() as session:
        session["locale"] = "es"

    page = _text(test_client.get("/transfers"))

    assert "Transferencias" in page and "Nada espera tu respuesta." in page
