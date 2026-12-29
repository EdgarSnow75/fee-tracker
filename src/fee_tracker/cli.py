import argparse
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Engine

from fee_tracker import __version__
from fee_tracker.db import create_tables, make_engine
from fee_tracker.loader import (
    LoadError,
    LoadReport,
    add_channels,
    load_file,
    read_rows,
)
from fee_tracker.queries import CurrentFee, HistoryEntry, current_fees, fee_history
from fee_tracker.rules import SOURCES, cost_of

# Relative to the folder the command is run from.
DATA = Path("data")
PAYMENT = Decimal("10.00")


def main(
    argv: list[str] | None = None,
    today: date | None = None,
    now: datetime | None = None,
) -> int:
    parser = _make_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0

    # The clock is read here and passed down.
    today = today or date.today()
    now = now or datetime.now(UTC)

    engine = make_engine()
    try:
        if args.command == "demo":
            _demo(engine, args.by, now)
        elif args.command == "load":
            report = load_file(engine, args.source, args.file, args.by, now)
            print(format_report(report))
        elif args.command == "list":
            with engine.connect() as conn:
                print(format_list(current_fees(conn, args.on or today)))
        else:
            with engine.connect() as conn:
                entries = fee_history(conn, args.channel)
            print(format_history(args.channel, entries))
    except (LoadError, LookupError, OSError) as error:
        print(f"fees: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


def format_report(report: LoadReport) -> str:
    summary = (
        f"{report.file}: {report.rows_read} rows read, {report.saved} saved, "
        f"{report.already_known} already known, {len(report.refused)} refused"
    )
    lines = [summary]
    lines += [f"  line {line}: {reason}" for line, reason in report.refused]
    return "\n".join(lines)


def format_list(fees: list[CurrentFee]) -> str:
    lines = ["channel            percent  fixed  since       10.00 costs"]
    for current in fees:
        fee = current.fee
        if fee is None:
            lines.append(f"{current.channel:<19} no fee")
        else:
            lines.append(
                f"{current.channel:<19}{fee.percent:>7.2f}  {fee.fixed:>5.2f}  "
                f"{fee.valid_from}  {cost_of(PAYMENT, fee):>11}"
            )
    return "\n".join(lines)


def format_history(channel: str, entries: list[HistoryEntry]) -> str:
    lines = [channel]
    if not entries:
        lines.append("  no fee")
    for entry in entries:
        end = entry.valid_to or "further notice"
        period = f"{entry.fee.valid_from} to {end}"
        line = (
            f"  {period:<28}  {entry.fee.percent:.2f}% + {entry.fee.fixed:.2f}  "
            f"{entry.source}, entered by {entry.entered_by}"
        )
        if entry.approved_by is not None:
            line += f", approved by {entry.approved_by}"
        lines.append(line)
    return "\n".join(lines)


def _demo(engine: Engine, entered_by: str, now: datetime) -> None:
    """Empty the tables, add the channels and load the file of every source."""
    files = {source: DATA / "files" / f"{source}.csv" for source in SOURCES}
    # Read every file first, so that a bad one leaves the tables as they are.
    for source, path in files.items():
        read_rows(source, path)

    # One transaction: without the channels file, the tables are not emptied.
    with engine.begin() as conn:
        create_tables(conn)
        add_channels(conn, DATA / "channels.csv")

    for source, path in files.items():
        print(format_report(load_file(engine, source, path, entered_by, now)))


def _make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fees")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    demo = commands.add_parser("demo", help="empty the tables and load every file")
    load = commands.add_parser("load", help="load one source file")
    load.add_argument("source", metavar="SOURCE", choices=list(SOURCES))
    load.add_argument("file", metavar="FILE", type=Path)
    for command in (demo, load):
        command.add_argument("--by", metavar="NAME", required=True)

    listing = commands.add_parser("list", help="show the fee of every channel")
    listing.add_argument(
        "--on", metavar="YYYY-MM-DD", type=date.fromisoformat, help="default: today"
    )

    history = commands.add_parser("history", help="show the fees of one channel")
    history.add_argument("channel", metavar="CHANNEL")
    return parser
