import os

import pytest

from submit import db

if not os.environ.get("PGHOST"):
    pytest.skip("set PGHOST, PGUSER, PGPASSWORD and PGDATABASE to run the tests", allow_module_level=True)


@pytest.fixture(autouse=True)
def schema():
    with db.connect() as conn:
        conn.execute("DROP SCHEMA IF EXISTS submissions CASCADE")
    db.ensure_schema()


@pytest.fixture
def conn():
    with db.connect() as connection:
        yield connection
