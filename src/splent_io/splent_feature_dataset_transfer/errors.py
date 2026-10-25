"""What an offer or an answer can be refused for.

Each refusal carries its message marked for the catalog, with its
``%(...)s`` parameters. ``str(exc)`` is the message in English, the words
API v1 has always answered with (CO-1), and ``exc.text()`` the message in
the language of the request, for the pages. They are DatasetOwnershipErrors,
as dataset raised them while the offers were its own, so whoever caught
those (dataset_api) catches these.
"""

from flask_babel import force_locale
from flask_babel import lazy_gettext as _l

from splent_io.splent_feature_dataset.errors import DatasetOwnershipError


class TransferError(DatasetOwnershipError):
    """An offer or an answer that cannot be made, with why, for a person."""

    def __init__(self, message, **params):
        self.message = message
        self.params = params
        super().__init__(self._english())

    def _english(self) -> str:
        try:
            with force_locale("en"):
                return self.text()
        except RuntimeError:
            # No app to ask: the message as it was written.
            return self.text()

    def text(self) -> str:
        """The message in the language of the request."""
        text = str(self.message)
        return text % self.params if self.params else text


class TooManyOffers(TransferError):
    """The account made as many offers in a day as the hub lets it.
    ``retry_after`` is the seconds until it can make one more."""

    def __init__(self, limit: int, retry_after: int):
        self.limit = limit
        self.retry_after = retry_after
        super().__init__(
            _l(
                "You made %(limit)s transfer offers in the last day, as many as "
                "this hub takes. Try again later."
            ),
            limit=limit,
        )
