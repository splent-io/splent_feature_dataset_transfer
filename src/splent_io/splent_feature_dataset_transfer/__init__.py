"""Transfers: a dataset lineage offered to another account (DL-17).

- The offers and their rules (services.py, TransferService): one answer
  whether or not what the sender named is an account, offers that lapse
  (DATASET_TRANSFER_EXPIRY_DAYS), answers locked against each other, one
  live offer per lineage, and DATASET_TRANSFER_MAX_OFFERS_PER_DAY offers a
  day per account. dataset moves the lineage once an offer is accepted
  (LineageService.change_owner); it kept the offers up to 0.13.0, and this
  feature took their table over with them.
- On the web (routes.py): the offer from a dataset's page (hooks.py), and
  the account's inbox, Transfers in the Account section of the menu, with
  the count of what waits for its answer. The recipient is mailed a signed
  link to the offer, sent once.
- API v1's transfer routes are dataset_api's, which asks TransferService:
  a product that has both serves them at uvlhub 2.12's addresses (CO-1).
"""

from flask_babel import lazy_gettext as _l
from splent_framework.blueprints.base_blueprint import create_blueprint
from splent_framework.nav.menu_registry import (
    register_menu_item,
    register_user_menu_item,
)
from splent_framework.services.service_locator import register_service

from splent_io.splent_feature_dataset_transfer.services import TransferService

dataset_transfer_bp = create_blueprint(__name__)

#: The screens of the inbox, which its menu entry is current on.
INBOX_ENDPOINTS = ("dataset_transfer.inbox", "dataset_transfer.offer_page")


def init_feature(app):
    # The name dataset registered it with, which dataset_api's routes ask.
    register_service(app, "TransferService", TransferService)
    _register_menus()


def _waiting():
    from flask_login import current_user

    return TransferService().waiting_for(current_user)


def _register_menus():
    """Transfers, in the Account section of the application shell's sidebar
    and of the user menu, after Edit profile, with the count of the offers
    that wait for the account's answer."""
    register_menu_item(
        "dataset_transfers",
        _l("Transfers"),
        endpoint="dataset_transfer.inbox",
        icon="repeat",
        section="account",
        order=30,
        badge=_waiting,
        match=INBOX_ENDPOINTS,
    )
    register_user_menu_item(
        "user_dataset_transfers",
        _l("Transfers"),
        endpoint="dataset_transfer.inbox",
        icon="repeat",
        section="account",
        order=30,
        badge=_waiting,
        match=INBOX_ENDPOINTS,
    )


def inject_context_vars(app):
    return {}
