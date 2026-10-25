"""dataset_transfer0001 and 0002 against the test database.

The table as dataset's 7e2d3e88f41c made it, with offers in it, is taken
over as it is (0001) and given what DL-17 adds (0002); a database without
it gets it from 0001. The two end the same. The tables go back to what the
models say when each test ends.
"""

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from splent_framework.db import db
from splent_framework.fixtures.fixtures import _reset_db

from splent_io.splent_feature_auth.models import User

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
TABLE = "dataset_transfer_request"
CREATED = datetime(2024, 5, 1, 12, 0, 0)


def _load(filename):
    spec = importlib.util.spec_from_file_location(
        f"{filename[:-3]}_under_test", VERSIONS / filename
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIRST = _load("dataset_transfer0001_requests.py")
RULES = _load("dataset_transfer0002_offer_rules.py")


def _run(module, step):
    # The ORM session lets go of the tables first, or MariaDB makes the
    # ALTER wait for it.
    db.session.remove()
    with db.engine.connect() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(module, step)()
        connection.commit()


def _execute(sql, **params):
    with db.engine.begin() as connection:
        return connection.execute(sa.text(sql), params)


def _columns():
    return {c["name"]: c for c in sa.inspect(db.engine).get_columns(TABLE)}


def _rows():
    with db.engine.connect() as connection:
        return {
            row.id: dict(row._mapping)
            for row in connection.execute(sa.text(f"SELECT * FROM {TABLE}"))
        }


@pytest.fixture
def no_table(test_app, make_user, make_lineage):
    """The database without the table, two accounts and a lineage of two
    versions to offer: the accounts' ids and the versions'."""
    with test_app.app_context():
        _reset_db()
        users = [make_user("ada@example.com").id, make_user("bob@example.org").id]
        owner = db.session.get(User, users[0])
        versions = [dataset.id for dataset in make_lineage(owner, versions=2)]
        db.session.remove()
        _execute(f"DROP TABLE {TABLE}")
        yield users, versions
        _reset_db()


def _offer(users, dataset_id, status="PENDING", created=CREATED):
    return _execute(
        f"INSERT INTO {TABLE} (dataset_id, from_user_id, to_user_id, status, created_at) "
        "VALUES (:d, :f, :t, :s, :c)",
        d=dataset_id,
        f=users[0],
        t=users[1],
        s=status,
        c=created,
    ).lastrowid


def _as_dataset_made_it():
    """The table as 7e2d3e88f41c made it: 0001's own create is that one."""
    _run(FIRST, "upgrade")


def test_a_new_database_gets_the_table_and_ends_as_a_taken_over_one(no_table):
    _run(FIRST, "upgrade")
    _run(RULES, "upgrade")
    made = {
        name: (c["type"].__class__.__name__, c["nullable"])
        for name, c in _columns().items()
    }

    users, (v1, _v2) = no_table
    _run(RULES, "downgrade")
    _offer(users, v1)
    _run(FIRST, "upgrade")  # taken over: nothing created, nothing lost
    _run(RULES, "upgrade")
    taken = {
        name: (c["type"].__class__.__name__, c["nullable"])
        for name, c in _columns().items()
    }

    assert made == taken
    assert taken["to_user_id"][1] is True
    assert len(_rows()) == 1


def test_the_takeover_keeps_the_offers_and_their_ids(no_table):
    users, (v1, v2) = no_table
    _as_dataset_made_it()
    answered = _offer(users, v1, "DECLINED")
    waiting = _offer(users, v2)

    _run(FIRST, "upgrade")
    _run(RULES, "upgrade")

    rows = _rows()
    assert set(rows) == {answered, waiting}
    assert (
        rows[answered]["pending_key"] is None and rows[answered]["expires_at"] is None
    )
    assert rows[waiting]["pending_key"] == f"lineage:{v1}"
    assert rows[waiting]["expires_at"] > datetime.now()


def test_two_pending_offers_of_a_lineage_keep_the_oldest(no_table):
    users, (v1, v2) = no_table
    _as_dataset_made_it()
    oldest = _offer(users, v2, created=datetime(2024, 1, 1))
    newer = _offer(users, v1, created=datetime(2024, 2, 1))

    _run(RULES, "upgrade")

    rows = _rows()
    assert rows[oldest]["status"] == "PENDING"
    assert rows[oldest]["pending_key"] == f"lineage:{v1}"
    assert (rows[newer]["status"], rows[newer]["cancel_reason"]) == (
        "CANCELLED",
        "duplicate",
    )
    assert rows[newer]["pending_key"] is None


def test_the_key_refuses_a_second_live_offer(no_table):
    users, (v1, _v2) = no_table
    _as_dataset_made_it()
    _run(RULES, "upgrade")
    first = _offer(users, v1)
    _execute(f"UPDATE {TABLE} SET pending_key = 'lineage:1' WHERE id = :id", id=first)
    second = _offer(users, v1)

    with pytest.raises(sa.exc.IntegrityError):
        _execute(
            f"UPDATE {TABLE} SET pending_key = 'lineage:1' WHERE id = :id", id=second
        )


def test_the_downgrade_lets_go_of_the_offers_to_nobody(no_table):
    users, (v1, _v2) = no_table
    _as_dataset_made_it()
    _run(RULES, "upgrade")
    kept = _offer(users, v1, "DECLINED")
    blind = _offer(users, v1, "CANCELLED")
    _execute(f"UPDATE {TABLE} SET to_user_id = NULL WHERE id = :id", id=blind)

    _run(RULES, "downgrade")

    assert set(_rows()) == {kept}
    assert _columns()["to_user_id"]["nullable"] is False
    assert "pending_key" not in _columns()


def test_the_first_downgrade_keeps_a_table_with_offers(no_table):
    users, (v1, _v2) = no_table
    _as_dataset_made_it()
    _offer(users, v1, "ACCEPTED")

    _run(FIRST, "downgrade")
    assert sa.inspect(db.engine).has_table(TABLE)

    _execute(f"DELETE FROM {TABLE}")
    _run(FIRST, "downgrade")
    assert not sa.inspect(db.engine).has_table(TABLE)
