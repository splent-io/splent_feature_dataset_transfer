"""dataset_transfer's parameters, as product:validate and the framework
read them: how long an offer waits, and how many an account makes a day."""

import tomllib
from pathlib import Path

import pytest
from flask import Flask
from splent_framework.params import runtime
from splent_framework.params.schema import ParamError, parse_schema, read_pyproject

from splent_io import splent_feature_dataset_transfer
from splent_io.splent_feature_dataset_transfer import config

PYPROJECT = (
    Path(splent_feature_dataset_transfer.__file__).resolve().parents[3]
    / "pyproject.toml"
)


@pytest.fixture(scope="module")
def declared():
    splent = tomllib.loads(PYPROJECT.read_text())["tool"]["splent"]
    assert set(splent["config"]) == set(splent["config_schema"])
    return parse_schema(
        "splent_feature_dataset_transfer", splent["config_schema"], splent["config"]
    )


def test_every_key_has_a_schema_that_reads(declared):
    assert declared.errors == []
    assert set(declared.params) == {
        "DATASET_TRANSFER_EXPIRY_DAYS",
        "DATASET_TRANSFER_MAX_OFFERS_PER_DAY",
    }
    for param in declared.params.values():
        param.convert(param.default)


@pytest.mark.parametrize(
    "key, value",
    [
        ("DATASET_TRANSFER_EXPIRY_DAYS", "0"),
        ("DATASET_TRANSFER_EXPIRY_DAYS", "a fortnight"),
        ("DATASET_TRANSFER_MAX_OFFERS_PER_DAY", "-1"),
    ],
)
def test_a_value_the_schema_refuses(declared, key, value):
    with pytest.raises(ParamError):
        declared.get(key).convert(value)


def test_the_framework_resolves_the_defaults(declared, monkeypatch):
    """config.py reads nothing: the framework puts every key in app.config,
    typed."""
    for key in declared.params:
        monkeypatch.delenv(key, raising=False)
    app = Flask(__name__)
    registry = runtime.ParamRegistry()
    registry.add(
        read_pyproject(
            "splent_feature_dataset_transfer", tomllib.loads(PYPROJECT.read_text())
        )
    )
    app.extensions[runtime.PARAMS_KEY] = registry

    config.inject_config(app)
    runtime.resolve_feature(app, "splent_io.splent_feature_dataset_transfer")

    assert {key: app.config[key] for key in declared.params} == {
        "DATASET_TRANSFER_EXPIRY_DAYS": 14,
        "DATASET_TRANSFER_MAX_OFFERS_PER_DAY": 10,
    }
