import os
from importlib import resources

from sqlalchemy import Connection, Engine, create_engine

DEFAULT_URL = "postgresql+psycopg://fee_tracker_admin@localhost:5432/fee_tracker"


def make_engine(url: str | None = None) -> Engine:
    """Make an engine whose connections all use the UTC time zone."""
    if url is None:
        url = os.environ.get("FEES_DB", DEFAULT_URL)
    return create_engine(url, connect_args={"options": "-c timezone=UTC"})


def create_tables(conn: Connection) -> None:
    """Run schema.sql, which drops any existing tables first.

    The caller owns the transaction: nothing is committed here.
    """
    schema = resources.files("fee_tracker").joinpath("schema.sql")
    # no_parameters lets psycopg run several statements in one call.
    conn.exec_driver_sql(
        schema.read_text(encoding="utf-8"),
        execution_options={"no_parameters": True},
    )
