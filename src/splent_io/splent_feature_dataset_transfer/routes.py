"""The offers on the web, for the accounts that make and answer them.

- /datasets/<id>/transfer: the owner of a dataset offers its lineage to the
  account at an address, with a note. Whether or not the address has an
  account, the page says the same, and the offer waits in the sender's
  inbox as any other.
- /transfers: the account's inbox. What waits for its answer, with accept
  and decline; what it offered, with withdraw while nobody answered; and
  what became of the rest.
- /transfers/offers/<token>: the page of one offer, which the mail to its
  recipient links to, signed. It answers its recipient alone, signed in: a
  link that is not genuine, has expired or is opened by another account is
  a 404, which gives nothing away.
- /transfers/<id>/accept, /decline, /cancel: the answers, posted from
  either page.
"""

from flask import abort, flash, redirect, render_template, request, url_for
from flask_babel import gettext as _
from flask_login import current_user

from splent_io.splent_feature_auth.decorators import login_required
from splent_io.splent_feature_auth.tokens import keep_token_private
from splent_io.splent_feature_dataset.errors import DatasetOwnershipError
from splent_io.splent_feature_dataset.fair_metadata import site_publisher
from splent_io.splent_feature_dataset.models import DataSet
from splent_io.splent_feature_dataset_transfer import dataset_transfer_bp
from splent_io.splent_feature_dataset_transfer.errors import TransferError
from splent_io.splent_feature_dataset_transfer.forms import AnswerForm, OfferForm
from splent_io.splent_feature_dataset_transfer.models import DatasetTransferStatus
from splent_io.splent_feature_dataset_transfer.services import TransferService


def _account():
    return current_user._get_current_object()


def _refusal_text(exc: DatasetOwnershipError) -> str:
    """What to tell the reader about a refused offer or answer: this
    feature's read themselves in the request's language (errors.py), and
    dataset's, on a lineage that cannot move, are looked up as they are."""
    if isinstance(exc, TransferError):
        return exc.text()
    return _(str(exc))


def _own_dataset_or_404(dataset_id) -> DataSet:
    """The signed-in account's dataset ``dataset_id``, not withdrawn.
    Anything else is a 404, so an id gives nothing away."""
    from splent_framework.db import db

    dataset = db.session.get(DataSet, dataset_id)
    if dataset is None or dataset.user_id != current_user.id or dataset.is_withdrawn():
        abort(404)
    return dataset


def _party_or_404(transfer_id):
    transfer = TransferService().get(transfer_id)
    if transfer is None or current_user.id not in (
        transfer.from_user_id,
        transfer.to_user_id,
    ):
        abort(404)
    return transfer


def _back():
    """Where an answer returns: the page it was posted from when it is one
    of this feature's, the inbox otherwise."""
    target = request.form.get("next") or ""
    if target.startswith("/transfers") and not target.startswith("//"):
        return redirect(target)
    return redirect(url_for("dataset_transfer.inbox"))


# ── Offering ─────────────────────────────────────────────────────────────────


@dataset_transfer_bp.route(
    "/datasets/<int:dataset_id>/transfer", methods=["GET", "POST"]
)
@login_required
def offer_form(dataset_id):
    dataset = _own_dataset_or_404(dataset_id)
    service = TransferService()
    form = OfferForm()
    if form.validate_on_submit():
        address = form.email.data.strip()
        try:
            transfer = service.offer(
                dataset, _account(), email=address, message=form.message.data
            )
        except DatasetOwnershipError as exc:
            flash(_refusal_text(exc), "danger")
        else:
            # The same words whether or not the address has an account (DL-17).
            flash(
                _(
                    "If %(address)s is an account of %(site)s, it has been offered "
                    "the dataset and told by mail. Nothing moves until it accepts; "
                    "the offer lapses on %(date)s.",
                    address=address,
                    site=site_publisher().name,
                    date=transfer.expires_at.strftime("%Y-%m-%d"),
                ),
                "success",
            )
            return redirect(url_for("dataset_transfer.inbox"))
    return render_template(
        "dataset_transfer/offer.html",
        dataset=dataset,
        form=form,
        lineage=dataset.all_versions(),
        live=service.live_offer_of(dataset),
    )


# ── The inbox and the page of an offer ───────────────────────────────────────


@dataset_transfer_bp.route("/transfers", methods=["GET"])
@login_required
def inbox():
    me = current_user.id
    offers = TransferService().involving(me)
    pending = DatasetTransferStatus.PENDING
    return render_template(
        "dataset_transfer/inbox.html",
        incoming=[t for t in offers if t.to_user_id == me and t.status == pending],
        outgoing=[t for t in offers if t.from_user_id == me and t.status == pending],
        history=[t for t in offers if t.status != pending],
        form=AnswerForm(),
    )


@dataset_transfer_bp.route("/transfers/offers/<token>", methods=["GET"])
@login_required
def offer_page(token):
    transfer = TransferService().from_link(token, current_user)
    if transfer is None:
        abort(404)
    return render_template(
        "dataset_transfer/offer_page.html",
        transfer=transfer,
        dataset=transfer.dataset,
        form=AnswerForm(),
    )


@dataset_transfer_bp.after_request
def _the_link_stays_here(response):
    """The page of an offer carries its token in the address: no Referer,
    cache or script of another site gets it (auth's keep_token_private)."""
    if request.endpoint == "dataset_transfer.offer_page":
        keep_token_private(response)
    return response


# ── The answers ──────────────────────────────────────────────────────────────


def _answer(transfer_id, act, done):
    transfer = _party_or_404(transfer_id)
    if not AnswerForm().validate_on_submit():
        abort(400)
    try:
        act(TransferService(), transfer, _account())
    except DatasetOwnershipError as exc:
        flash(_refusal_text(exc), "danger")
    else:
        flash(done, "success")
    return _back()


@dataset_transfer_bp.route("/transfers/<int:transfer_id>/accept", methods=["POST"])
@login_required
def accept(transfer_id):
    return _answer(
        transfer_id,
        lambda service, transfer, me: service.accept(transfer, me),
        _("Accepted: the dataset and its versions are yours now."),
    )


@dataset_transfer_bp.route("/transfers/<int:transfer_id>/decline", methods=["POST"])
@login_required
def decline(transfer_id):
    return _answer(
        transfer_id,
        lambda service, transfer, me: service.decline(transfer, me),
        _("Declined: the dataset stays with its owner."),
    )


@dataset_transfer_bp.route("/transfers/<int:transfer_id>/cancel", methods=["POST"])
@login_required
def cancel(transfer_id):
    return _answer(
        transfer_id,
        lambda service, transfer, me: service.cancel(transfer, me),
        _("Withdrawn: the offer can no longer be accepted."),
    )
