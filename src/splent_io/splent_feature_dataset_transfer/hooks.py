"""Template hooks for splent_feature_dataset_transfer.

- dataset.view.actions, in the actions of a dataset's page, for its owner:
  the way to offer it to another account, or, while an offer of its
  lineage waits, to whom it went and the way to withdraw it. Nothing for
  anybody else, nor for a withdrawn dataset, which nobody takes over.
"""

from flask import render_template
from flask_login import current_user
from markupsafe import Markup

from splent_framework.hooks.template_hooks import register_template_hook


def transfer_action(dataset):
    if not (
        getattr(current_user, "is_authenticated", False)
        and dataset.user_id == current_user.id
        and not dataset.is_withdrawn()
    ):
        return ""
    from splent_io.splent_feature_dataset_transfer.services import TransferService

    return Markup(
        render_template(
            "hooks/transfer_action.html",
            dataset=dataset,
            live=TransferService().live_offer_of(dataset),
        )
    )


register_template_hook("dataset.view.actions", transfer_action, order=40)
