import argparse
import os
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path

from openai import OpenAI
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
from fee_tracker.model import ModelError, ask_model, model_settings
from fee_tracker.proposals import (
    Ask,
    Proposal,
    ReadResult,
    approve,
    find_notices,
    read_notice,
    refuse,
    waiting_proposals,
)
from fee_tracker.queries import CurrentFee, HistoryEntry, current_fees, fee_history
from fee_tracker.rules import SOURCES, Fee, cost_of

# Relative to the folder the command is run from.
DATA = Path("data")
PROMPT = Path("prompts") / "notice.txt"
PAYMENT = Decimal("10.00")


def main(
    argv: list[str] | None = None,
    today: date | None = None,
    now: datetime | None = None,
    ask: Ask | None = None,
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
        elif args.command == "read":
            _read(engine, args.paths, ask, now)
        elif args.command == "review":
            _review(engine, args.by, now)
        else:
            with engine.connect() as conn:
                entries = fee_history(conn, args.channel)
            print(format_history(args.channel, entries))
    except (LoadError, LookupError, ModelError, OSError) as error:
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


def format_read(result: ReadResult) -> str:
    lines = [f"{result.notice}: proposal {result.proposal_id}, {result.status}"]
    if result.status == "waiting":
        old = _amounts(result.old) if result.old else "no fee"
        lines.append(
            f"  {result.channel}: {old} -> {_amounts(result.new)}, "
            f"from {result.new.valid_from}"
        )
    lines += [f"  {line}" for line in result.reasons + result.warnings]
    return "\n".join(lines)


def format_proposal(proposal: Proposal) -> str:
    current = proposal.current
    now = f"{_amounts(current)}, since {current.valid_from}" if current else "no fee"
    fields = [
        ("channel", proposal.channel),
        ("now", now),
        ("new", f"{_amounts(proposal.new)}, from {proposal.new.valid_from}"),
        ("sentence", proposal.sentence or "none"),
        *[("warning", warning) for warning in proposal.warnings],
    ]
    lines = [f"proposal {proposal.id}, from {proposal.notice}"]
    lines += [f"  {label:<10}{value}" for label, value in fields]
    return "\n".join(lines)


def format_decision(proposal: Proposal, decision: str) -> str:
    """The line printed after a proposal is approved or refused."""
    old, new = proposal.current, proposal.new
    # The fixed fee is only named when it changes too.
    if old is not None and old.fixed == new.fixed:
        change = f"from {old.percent:.2f}% to {new.percent:.2f}%"
    else:
        change = f"from {_amounts(old) if old else 'no fee'} to {_amounts(new)}"
    return f"Proposal {proposal.id} {proposal.channel} fee change {change} {decision}"


def _amounts(fee: Fee) -> str:
    return f"{fee.percent:.2f}% + {fee.fixed:.2f}"


def _read(engine: Engine, paths: list[Path], ask: Ask | None, now: datetime) -> None:
    settings = model_settings(os.environ)
    if ask is None:
        client = OpenAI(base_url=settings.url, api_key=settings.key)
        ask = partial(ask_model, client, settings.model)
    template = PROMPT.read_text(encoding="utf-8-sig")
    for path in find_notices(paths):
        result = read_notice(engine, path, ask, template, settings.model, now)
        print(format_read(result))


def _review(engine: Engine, name: str, now: datetime) -> None:
    """Ask about each waiting proposal. No transaction is open meanwhile."""
    last = 0
    while True:
        # Read again each time: an approval changes the fee that is shown.
        with engine.connect() as conn:
            pending = [p for p in waiting_proposals(conn) if p.id > last]
        if not pending:
            return
        if last:  # a blank line between one proposal and the next
            print()
        proposal = pending[0]
        last = proposal.id
        print(format_proposal(proposal))

        choice = _ask_choice()
        if choice is None:
            return
        if choice == "s":
            continue
        if choice == "a":
            decide, decision = approve, "approved"
        else:
            decide, decision = refuse, "refused"
        reason = decide(engine, proposal, name, now)
        print(f"not saved: {reason}" if reason else format_decision(proposal, decision))


def _ask_choice() -> str | None:
    """Ask until the answer is a, r or s. None if there is no more input."""
    while True:
        try:
            choice = input("approve, refuse or skip? [a/r/s] ").strip().lower()
        except EOFError:
            return None
        if choice in ("a", "r", "s"):
            return choice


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

    read = commands.add_parser("read", help="propose fees from notices")
    read.add_argument("paths", metavar="PATH", type=Path, nargs="+")

    review = commands.add_parser("review", help="approve or refuse the proposals")
    review.add_argument("--by", metavar="NAME", required=True)
    return parser
