import os

from sqlalchemy import inspect, make_url, text

from fee_tracker.db import DEFAULT_URL, create_tables, make_engine

TEST_DATABASE = "fee_tracker_test"
TABLES = {"channels", "fee_versions", "refused_rows", "proposals"}


def make_test_engine():
    # Keep the server and login from FEES_DB, but never its database.
    url = make_url(os.environ.get("FEES_DB", DEFAULT_URL))
    return make_engine(url.set(database=TEST_DATABASE))


def test_create_tables_makes_the_tables():
    engine = make_test_engine()
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            # create_tables drops tables, so check where we are first.
            database = conn.scalar(text("SELECT current_database()"))
            assert database == TEST_DATABASE
            # Start without the tables, so that leftovers cannot pass the test.
            conn.execute(text("DROP TABLE IF EXISTS proposals, refused_rows, fee_versions, channels"))

            create_tables(conn)

            assert TABLES <= set(inspect(conn).get_table_names())
        finally:
            transaction.rollback()
    engine.dispose()
