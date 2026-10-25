from flask import render_template
from splent_io.splent_feature_dataset_transfer import dataset_transfer_bp


@dataset_transfer_bp.route("/dataset_transfer", methods=["GET"])
def index():
    return render_template("dataset_transfer/index.html")
