import smtplib

import pytest

from splent_framework.fixtures.fixtures import *  # noqa: F401,F403

PASSWORD = "secret-123456"


@pytest.fixture(autouse=True)
def a_hub_of_its_own(tmp_path, monkeypatch, test_app):
    """Every test keeps its files under tmp_path, publishes nothing, and
    offers with this feature's defaults, whatever the product says."""
    monkeypatch.setenv("PROTECTED_UPLOADS_DIR", str(tmp_path / "protected"))
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("WORKING_DIR", str(tmp_path))
    for key, value in {
        "DATASET_TRANSFER_EXPIRY_DAYS": 14,
        "DATASET_TRANSFER_MAX_OFFERS_PER_DAY": 10,
        "DATASET_PUBLISHER_NAME": "Model Archive",
    }.items():
        monkeypatch.setitem(test_app.config, key, value)


# ── Mail ─────────────────────────────────────────────────────────────────────


class FakeMail:
    """The mails sent, as (to, subject, body, options), whether or not the
    app has mail."""

    sent: list = []

    def send(self, to, subject, body, reply_to=None, **options):
        type(self).sent.append((to, subject, body, options))
        return True


@pytest.fixture
def mails(test_app, monkeypatch):
    from splent_framework.services.service_locator import register_service

    monkeypatch.setattr(
        test_app, "splent_services", dict(getattr(test_app, "splent_services", {}))
    )
    FakeMail.sent = []
    register_service(test_app, "MailService", FakeMail)
    return FakeMail.sent


class FakeServer:
    """What a fake SMTP server was sent; ``refusals`` are raised by
    send_message in order, one per attempt."""

    def __init__(self):
        self.sent = []
        self.refusals = []

    def factory(self):
        server = self

        class Connection:
            def __init__(self, host, port, timeout=None, context=None):
                pass

            def starttls(self, context=None):
                pass

            def login(self, username, password):
                pass

            def send_message(self, message):
                if server.refusals:
                    raise server.refusals.pop(0)
                server.sent.append(message)

            def quit(self):
                pass

            def close(self):
                pass

        return Connection


@pytest.fixture
def smtp(test_app, monkeypatch):
    """mail's own MailService, sending to a fake SMTP server, with an empty
    outbox."""
    from splent_framework.db import db
    from splent_io.splent_feature_mail.models import MailOutbox

    server = FakeServer()
    monkeypatch.setattr(smtplib, "SMTP", server.factory())
    monkeypatch.setattr(smtplib, "SMTP_SSL", server.factory())
    for key, value in {
        "MAIL_HOST": "smtp.example.org",
        "MAIL_PORT": 2525,
        "MAIL_USE_TLS": False,
        "MAIL_USE_SSL": False,
        "MAIL_USERNAME": "",
        "MAIL_PASSWORD": "",
        "MAIL_FROM": "hub@example.org",
    }.items():
        monkeypatch.setitem(test_app.config, key, value)
    with test_app.app_context():
        db.session.query(MailOutbox).delete()
        db.session.commit()
    return server


# ── Accounts and datasets ────────────────────────────────────────────────────


@pytest.fixture
def make_user():
    """An account that may sign in (call inside an app context), or one
    switched off with ``active=False``."""
    from splent_io.splent_feature_auth.repositories import UserRepository

    def _make(email="ada@example.com", active=True):
        return UserRepository().create(email=email, password=PASSWORD, active=active)

    return _make


@pytest.fixture
def make_lineage():
    """A published dataset of ``user`` and its later versions (call inside an
    app context), oldest first; a draft with ``published=False``. A DOI is
    what makes a row published."""
    from splent_framework.db import db
    from splent_io.splent_feature_dataset.models import Author, DataSet, DSMetaData

    def _make(user, versions=1, title="Some models", published=True):
        lineage = []
        for number in range(1, versions + 1):
            meta = DSMetaData(
                title=title,
                description="What they are",
                dataset_doi=(
                    f"10.5072/transfer.{user.id}.{len(lineage)}.{title.split()[0]}"
                    if published
                    else None
                ),
            )
            db.session.add(meta)
            db.session.flush()
            db.session.add(
                Author(
                    name="Lovelace, Ada", affiliation="Engine", ds_meta_data_id=meta.id
                )
            )
            dataset = DataSet(
                user_id=user.id,
                ds_meta_data_id=meta.id,
                dataset_version=number,
                dataset_origin_id=lineage[-1].id if lineage else None,
            )
            db.session.add(dataset)
            db.session.commit()
            lineage.append(dataset)
        return lineage

    return _make


@pytest.fixture
def login(test_client):
    def _login(email="ada@example.com"):
        test_client.get("/logout")
        test_client.post("/login", data={"email": email, "password": PASSWORD})

    return _login
