from flask_babel import lazy_gettext as _l
from flask_wtf import FlaskForm
from wtforms import EmailField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional

from splent_io.splent_feature_dataset_transfer.models import (
    ADDRESS_LENGTH,
    MESSAGE_LENGTH,
)


class OfferForm(FlaskForm):
    """The owner offers a dataset to the account at an address."""

    email = EmailField(
        _l("Address of the account"),
        validators=[DataRequired(), Email(), Length(max=ADDRESS_LENGTH)],
    )
    message = TextAreaField(
        _l("A note for them"), validators=[Optional(), Length(max=MESSAGE_LENGTH)]
    )


class AnswerForm(FlaskForm):
    """Accept, decline or cancel: nothing but its CSRF token."""
