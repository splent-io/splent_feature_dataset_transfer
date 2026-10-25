"""A refusal reads in English where API v1 answers it (CO-1), and in the
language of the request on the pages."""

from flask_babel import force_locale
from flask_babel import lazy_gettext as _l

from splent_io.splent_feature_dataset.errors import DatasetOwnershipError
from splent_io.splent_feature_dataset_transfer.errors import (
    TooManyOffers,
    TransferError,
)
from splent_io.splent_feature_dataset_transfer.models import (
    STATUS_WORDS,
    DatasetTransferStatus,
)


def test_a_refusal_is_english_for_the_api_and_spanish_for_a_spanish_page(test_app):
    with test_app.test_request_context("/"), force_locale("es"):
        error = TransferError(
            _l("This transfer is already %(status)s."),
            status=STATUS_WORDS[DatasetTransferStatus.DECLINED],
        )

        assert str(error) == "This transfer is already declined."
        assert error.text() == "Esta transferencia ya está rechazada."


def test_dataset_api_catches_them_as_it_caught_datasets(test_app):
    with test_app.test_request_context("/"):
        error = TooManyOffers(10, 3600)

    assert isinstance(error, DatasetOwnershipError)
    assert (error.limit, error.retry_after) == (10, 3600)
    assert "10 transfer offers in the last day" in str(error)
