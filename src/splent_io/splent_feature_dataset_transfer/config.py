"""
dataset_transfer feature configuration.

Reads this feature's environment variables into Flask app.config, which is
what templates and services see. Every value has a working default, so the
feature needs no .env entry to run.

[tool.splent.config_schema] in pyproject.toml declares the type and limits
of every key, and the framework resolves them itself right after
inject_config, over what this module wrote.

To regenerate from source code: splent feature:inject-config splent_feature_dataset_transfer
"""

import os

#: Days an offer waits for its answer.
DEFAULT_EXPIRY_DAYS = 14

#: Offers an account makes in a day.
DEFAULT_MAX_OFFERS_PER_DAY = 10


def _whole(raw, default: int) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def inject_config(app):
    app.config.update(
        {
            # How long an offer waits before it lapses (DL-17).
            "DATASET_TRANSFER_EXPIRY_DAYS": _whole(
                os.getenv("DATASET_TRANSFER_EXPIRY_DAYS"), DEFAULT_EXPIRY_DAYS
            ),
            # How many offers an account makes in a day, 0 for no limit.
            "DATASET_TRANSFER_MAX_OFFERS_PER_DAY": _whole(
                os.getenv("DATASET_TRANSFER_MAX_OFFERS_PER_DAY"),
                DEFAULT_MAX_OFFERS_PER_DAY,
            ),
        }
    )
