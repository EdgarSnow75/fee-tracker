"""Save what was read from notices and let a person decide on it."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text

from fee_tracker.loader import LoadError, fees_of, save_fee
from fee_tracker.notice import Judgement, build_prompt, judge_reply, make_form
from fee_tracker.rules import Fee, check_fee

# (prompt, notice, form) -> the raw reply of the model
Ask = Callable[[str, str, type[BaseModel]], str]

DECIDED = ("approved", "refused")
ALREADY_DECIDED = "somebody else has already decided"


@dataclass(frozen=True)
class ReadResult:
    notice: str
    proposal_id: int
    status: str
    channel: str | None
    old: Fee | None
    new: Fee | None
    reasons: list[str]
    warnings: list[str]


@dataclass(frozen=True)
class Proposal:
    id: int
    notice: str
    channel: str
    current: Fee | None
    new: Fee
    sentence: str | None
    warnings: list[str]
    created_at: datetime


def find_notices(paths: list[Path]) -> list[Path]:
    """The files to read. A folder gives its .txt files by name."""
    notices = []
    for path in paths:
        if path.is_dir():
            notices += sorted(path.glob("*.txt"), key=lambda found: found.name)
        else:
            notices.append(path)
    return notices


def read_notice(
    engine: Engine,
    path: Path,
    ask: Ask,
    template: str,
    model: str,
    now: datetime,
) -> ReadResult:
    """Ask about one notice and save its proposal."""
    try:
        notice = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise LoadError(f"{path.name}: {error}") from error

    with engine.connect() as conn:
        channels = _channel_ids(conn)
        found = _proposal_of(conn, path.name)
    if found and found.status in DECIDED:
        return _decided(path.name, found.id, found.status)

    # No transaction is open while the model answers.
    form = make_form(list(channels))
    reply = ask(build_prompt(template, list(channels)), notice, form)

    with engine.begin() as conn:
        # One writer at a time, so that a notice cannot get two proposals.
        conn.execute(text("LOCK TABLE proposals IN SHARE ROW EXCLUSIVE MODE"))
        found = _proposal_of(conn, path.name)
        if found and found.status in DECIDED:
            return _decided(path.name, found.id, found.status)
        latest_fees = {
            name: fees_of(conn, channel_id)[1] for name, channel_id in channels.items()
        }
        judgement = judge_reply(reply, notice, form, latest_fees)
        proposal_id = _write(
            conn,
            found.id if found else None,
            _values(judgement, channels, path.name, reply, model, now),
        )
    return ReadResult(
        path.name,
        proposal_id,
        judgement.status,
        judgement.channel,
        latest_fees.get(judgement.channel),
        judgement.fee,
        judgement.reasons,
        judgement.warnings,
    )


def waiting_proposals(conn: Connection) -> list[Proposal]:
    """The proposals that nobody has decided on, by id."""
    result = conn.execute(
        text(
            "SELECT p.id, p.notice, c.channel_name, p.percent, p.fixed, "
            "p.valid_from, p.sentence, p.remarks, p.created_at, "
            "f.percent AS now_percent, f.fixed AS now_fixed, "
            "f.valid_from AS now_valid_from "
            "FROM proposals p JOIN channels c ON c.id = p.channel_id "
            "LEFT JOIN fee_versions f "
            "ON f.channel_id = p.channel_id AND f.valid_to IS NULL "
            "WHERE p.status = :status ORDER BY p.id"
        ),
        {"status": "waiting"},
    )
    return [
        Proposal(
            row.id,
            row.notice,
            row.channel_name,
            None
            if row.now_valid_from is None
            else Fee(row.now_percent, row.now_fixed, row.now_valid_from),
            Fee(row.percent, row.fixed, row.valid_from),
            row.sentence,
            row.remarks.splitlines(),
            row.created_at,
        )
        for row in result
    ]


def approve(engine: Engine, proposal: Proposal, name: str, now: datetime) -> str | None:
    """Save the new fee. Returns why it was not saved, or None."""
    # Leaving the block without a commit takes everything back.
    with engine.connect() as conn:
        channel_id = _decide(conn, proposal, "approved", name, now)
        if channel_id is None:
            return ALREADY_DECIDED
        # Nobody may change the fees between the check and the saving.
        conn.execute(text("LOCK TABLE fee_versions IN SHARE ROW EXCLUSIVE MODE"))
        known, latest = fees_of(conn, channel_id)
        verdict = check_fee(proposal.new, known, latest)
        if verdict.status == "known":
            return "this fee is already in"
        if verdict.status == "refused":
            return verdict.reason
        save_fee(
            conn,
            channel_id,
            proposal.new,
            source=proposal.notice,
            entered_by="fees read",
            now=now,
            approved_by=name,
        )
        conn.commit()
    return None


def refuse(engine: Engine, proposal: Proposal, name: str, now: datetime) -> str | None:
    """Mark the proposal refused. Returns why it was not saved, or None."""
    with engine.begin() as conn:
        if _decide(conn, proposal, "refused", name, now) is None:
            return ALREADY_DECIDED
    return None


def _decide(
    conn: Connection, proposal: Proposal, status: str, name: str, now: datetime
) -> int | None:
    """Mark a proposal, only if it still waits and is the one that was shown.

    Returns its channel id, or None if nothing was marked.
    """
    return conn.scalar(
        text(
            "UPDATE proposals SET status = :status, decided_by = :name, "
            "decided_at = :now WHERE id = :id AND status = :waiting "
            "AND created_at = :created_at RETURNING channel_id"
        ),
        {
            "status": status,
            "name": name,
            "now": now,
            "id": proposal.id,
            "waiting": "waiting",
            "created_at": proposal.created_at,
        },
    )


def _channel_ids(conn: Connection) -> dict[str, int]:
    result = conn.execute(text("SELECT channel_name, id FROM channels ORDER BY id"))
    return {name: channel_id for name, channel_id in result}


def _proposal_of(conn: Connection, notice: str):
    """The id and status of the proposal of a notice, or None."""
    return conn.execute(
        text("SELECT id, status FROM proposals WHERE notice = :notice"),
        {"notice": notice},
    ).first()


def _decided(notice: str, proposal_id: int, status: str) -> ReadResult:
    return ReadResult(notice, proposal_id, status, None, None, None, [], [])


def _values(
    judgement: Judgement,
    channels: dict[str, int],
    notice: str,
    reply: str,
    model: str,
    now: datetime,
) -> dict:
    """The columns of a proposal. A stopped one has no fee."""
    fee = judgement.fee
    return {
        "notice": notice,
        # PostgreSQL cannot store the zero character in text.
        "reply": reply.replace("\0", ""),
        "model": model,
        "remarks": "\n".join(judgement.reasons + judgement.warnings),
        "status": judgement.status,
        "channel_id": channels.get(judgement.channel),
        "percent": fee.percent if fee else None,
        "fixed": fee.fixed if fee else None,
        "valid_from": fee.valid_from if fee else None,
        "sentence": judgement.sentence,
        "created_at": now,
    }


def _write(conn: Connection, proposal_id: int | None, values: dict) -> int:
    """Add a proposal, or replace the one with this id. Returns the id."""
    if proposal_id is None:
        return conn.scalar(
            text(
                "INSERT INTO proposals (notice, reply, model, remarks, status, "
                "channel_id, percent, fixed, valid_from, sentence, created_at) "
                "VALUES (:notice, :reply, :model, :remarks, :status, :channel_id, "
                ":percent, :fixed, :valid_from, :sentence, :created_at) RETURNING id"
            ),
            values,
        )
    conn.execute(
        text(
            "UPDATE proposals SET notice = :notice, reply = :reply, model = :model, "
            "remarks = :remarks, status = :status, channel_id = :channel_id, "
            "percent = :percent, fixed = :fixed, valid_from = :valid_from, "
            "sentence = :sentence, created_at = :created_at WHERE id = :id"
        ),
        values | {"id": proposal_id},
    )
    return proposal_id
