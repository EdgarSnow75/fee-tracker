import csv
import os
from pathlib import Path

import pytest
from sqlalchemy import make_url, text

from fee_tracker.db import DEFAULT_URL, create_tables, make_engine

TEST_DATABASE = "fee_tracker_test"
ROOT = Path(__file__).parents[3]


@pytest.fixture
def root():
    return ROOT


@pytest.fixture
def test_url():
    # Keep the server and login from FEES_DB, but never its database.
    url = make_url(os.environ.get("FEES_DB", DEFAULT_URL))
    return url.set(database=TEST_DATABASE)


@pytest.fixture
def engine(test_url):
    """The test database with empty fee tables and the channels added."""
    engine = make_engine(test_url)
    with engine.begin() as conn:
        # create_tables drops tables, so check where we are first.
        assert conn.scalar(text("SELECT current_database()")) == TEST_DATABASE
        create_tables(conn)
        path = ROOT / "data" / "channels.csv"
        with path.open(encoding="utf-8", newline="") as file:
            conn.execute(
                text(
                    "INSERT INTO channels (channel_name, provider, kind, country) "
                    "VALUES (:name, :provider, :kind, :country)"
                ),
                list(csv.DictReader(file)),
            )
    yield engine
    engine.dispose()
