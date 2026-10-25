"""What dataset_transfer hears from auth: an account that goes takes the
offers it made or received with it, in the same transaction as its
deletion (user-deleting). Without that, the foreign keys to user refused
to delete any account that had ever made or received one; dataset let go
of them itself while they were its own."""

from splent_framework.signals.signal_utils import connect_signal


@connect_signal("user-deleting", "splent_feature_dataset_transfer")
def forget_the_account(sender, user, session, **kwargs):
    from splent_io.splent_feature_dataset_transfer.services import TransferService

    TransferService.forget_account(session, user.id)
