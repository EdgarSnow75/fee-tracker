"""Read fees back from the database."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, text

from fee_tracker.rules import Fee


@dataclass(frozen=True)
class CurrentFee:
    channel: str
    fee: Fee | None


@dataclass(frozen=True)
class HistoryEntry:
    fee: Fee
    valid_to: date | None
    source: str
    entered_by: str
    approved_by: str | None


def current_fees(conn: Connection, on: date) -> list[CurrentFee]:
    """Every channel by name, with the fee that applies on the given day."""
    result = conn.execute(
        text(
            "SELECT c.channel_name, f.percent, f.fixed, f.valid_from "
            "FROM channels c LEFT JOIN fee_versions f "
            "ON f.channel_id = c.id AND f.valid_from <= :day "
            "AND (f.valid_to IS NULL OR f.valid_to > :day) "
            "ORDER BY c.channel_name"
        ),
        {"day": on},
    )
    return [
        CurrentFee(name, None if valid_from is None else Fee(percent, fixed, valid_from))
        for name, percent, fixed, valid_from in result
    ]


def fee_history(conn: Connection, channel: str) -> list[HistoryEntry]:
    """The fees of one channel, oldest first.

    Raises LookupError if the channel is unknown.
    """
    channel_id = conn.scalar(
        text("SELECT id FROM channels WHERE channel_name = :name"), {"name": channel}
    )
    if channel_id is None:
        raise LookupError(f"unknown channel: {channel}")
    result = conn.execute(
        text(
            "SELECT percent, fixed, valid_from, valid_to, source, entered_by, "
            "approved_by FROM fee_versions WHERE channel_id = :channel_id "
            "ORDER BY valid_from"
        ),
        {"channel_id": channel_id},
    )
    return [
        HistoryEntry(
            Fee(row.percent, row.fixed, row.valid_from),
            row.valid_to,
            row.source,
            row.entered_by,
            row.approved_by,
        )
        for row in result
    ]
