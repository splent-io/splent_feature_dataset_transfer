from flask_wtf import FlaskForm
from wtforms import SubmitField


class SplentFeatureDatasetTransferForm(FlaskForm):
    submit = SubmitField("Save splent_feature_dataset_transfer")
