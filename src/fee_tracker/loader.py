"""Read a source file and save or refuse each of its rows."""

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import Connection, Engine, text

from fee_tracker.rules import SOURCES, Fee, check_fee, parse_row


class LoadError(Exception):
    """The file cannot be loaded at all."""


@dataclass(frozen=True)
class RawRow:
    line: int
    content: str
    cells: dict[str, str]


@dataclass(frozen=True)
class LoadReport:
    file: str
    rows_read: int
    saved: int
    already_known: int
    refused: list[tuple[int, str]]  # (line, reason)


def read_rows(source: str, path: Path) -> list[RawRow]:
    """Read the rows of a file. Raises LoadError if a column is missing."""
    form = SOURCES[source]
    try:
        # utf-8-sig drops the mark that Excel puts at the start of a file.
        with path.open(encoding="utf-8-sig", newline="") as file:
            lines = file.readlines()
        # strict: an unclosed quote must not swallow the rows after it.
        reader = csv.reader(lines, delimiter=form.delimiter, strict=True)

        header = [name.strip() for name in next(reader, [])]
        for column in form.columns:
            if column not in header:
                raise LoadError(f"{path.name}: no column named {column}")

        rows = []
        # line_num counts the lines the reader has used so far. A quoted value
        # can span lines, so a row is lines[start:end], not always one line.
        end = reader.line_num
        for values in reader:
            start, end = end, reader.line_num
            if not values:  # a blank line
                continue
            # A short row gets "" for the columns it does not reach.
            cells = dict.fromkeys(header, "") | dict(zip(header, values))
            content = "".join(lines[start:end]).rstrip("\r\n")
            rows.append(RawRow(start + 1, content, cells))
    except (csv.Error, UnicodeDecodeError) as error:
        raise LoadError(f"{path.name}: {error}") from error
    return rows


def add_channels(conn: Connection, path: Path) -> int:
    """Add the channels of a CSV file and return how many were added."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        channels = list(csv.DictReader(file))
    conn.execute(
        text(
            "INSERT INTO channels (channel_name, provider, kind, country) "
            "VALUES (:name, :provider, :kind, :country)"
        ),
        channels,
    )
    return len(channels)


def load_file(
    engine: Engine, source: str, path: Path, entered_by: str, now: datetime
) -> LoadReport:
    """Load one file in one transaction."""
    saved = 0
    already_known = 0
    refused = []
    with engine.begin() as conn:
        rows = read_rows(source, path)
        channel_ids = {
            name: channel_id
            for channel_id, name in conn.execute(
                text("SELECT id, channel_name FROM channels")
            )
        }
        conn.execute(
            text("DELETE FROM refused_rows WHERE file = :file"), {"file": path.name}
        )

        for row in rows:
            parsed = parse_row(source, row.cells, set(channel_ids))
            if isinstance(parsed, list):
                reason = "; ".join(parsed)
            else:
                channel_id = channel_ids[parsed.channel]
                known, latest = fees_of(conn, channel_id)
                verdict = check_fee(parsed.fee, known, latest)
                if verdict.status == "known":
                    already_known += 1
                    continue
                if verdict.status == "saved":
                    origin = f"{path.name} line {row.line}"
                    save_fee(conn, channel_id, parsed.fee, origin, entered_by, now)
                    saved += 1
                    continue
                reason = verdict.reason
            _refuse(conn, path.name, row, reason, now)
            refused.append((row.line, reason))

        # Raising here rolls the whole file back.
        if saved + already_known + len(refused) != len(rows):
            raise RuntimeError(f"{path.name}: the row counts do not add up")
    return LoadReport(path.name, len(rows), saved, already_known, refused)


def fees_of(conn: Connection, channel_id: int) -> tuple[list[Fee], Fee | None]:
    """Every fee of a channel, and the one with no end date."""
    result = conn.execute(
        text(
            "SELECT percent, fixed, valid_from, valid_to FROM fee_versions "
            "WHERE channel_id = :channel_id"
        ),
        {"channel_id": channel_id},
    )
    known = []
    latest = None
    for percent, fixed, valid_from, valid_to in result:
        fee = Fee(percent, fixed, valid_from)
        known.append(fee)
        if valid_to is None:
            latest = fee
    return known, latest


def save_fee(
    conn: Connection,
    channel_id: int,
    fee: Fee,
    source: str,
    entered_by: str,
    now: datetime,
    approved_by: str | None = None,
) -> None:
    """Close the open fee of the channel, if any, and add the new one."""
    conn.execute(
        text(
            "UPDATE fee_versions SET valid_to = :valid_from "
            "WHERE channel_id = :channel_id AND valid_to IS NULL"
        ),
        {"valid_from": fee.valid_from, "channel_id": channel_id},
    )
    conn.execute(
        text(
            "INSERT INTO fee_versions "
            "(channel_id, percent, fixed, valid_from, source, entered_by, "
            "entered_at, approved_by) "
            "VALUES (:channel_id, :percent, :fixed, :valid_from, :source, "
            ":entered_by, :entered_at, :approved_by)"
        ),
        {
            "channel_id": channel_id,
            "percent": fee.percent,
            "fixed": fee.fixed,
            "valid_from": fee.valid_from,
            "source": source,
            "entered_by": entered_by,
            "entered_at": now,
            "approved_by": approved_by,
        },
    )


def _refuse(
    conn: Connection, file: str, row: RawRow, reason: str, now: datetime
) -> None:
    conn.execute(
        text(
            "INSERT INTO refused_rows (file, content, reason, line, seen_at) "
            "VALUES (:file, :content, :reason, :line, :seen_at)"
        ),
        {
            "file": file,
            "content": row.content,
            "reason": reason,
            "line": row.line,
            "seen_at": now,
        },
    )
