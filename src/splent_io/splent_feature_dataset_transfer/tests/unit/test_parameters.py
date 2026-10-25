"""dataset_transfer's parameters, as product:validate and the framework
read them: how long an offer waits, and how many an account makes a day."""

import tomllib
from pathlib import Path

import pytest
from splent_framework.params.schema import ParamError, parse_schema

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


def test_config_reads_the_same_defaults(declared, monkeypatch):
    for key in declared.params:
        monkeypatch.delenv(key, raising=False)

    class App:
        config = {}

    config.inject_config(App)

    assert App.config == {
        key: param.convert(param.default) for key, param in declared.params.items()
    }
