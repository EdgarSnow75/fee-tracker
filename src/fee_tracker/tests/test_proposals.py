"""The read and review commands, with a fake in place of the model."""

import builtins
import csv
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from fee_tracker.cli import main
from fee_tracker.proposals import find_notices

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
PRACTICE = "data/notices/practice"
P1 = f"{PRACTICE}/p1.txt"
P2 = f"{PRACTICE}/p2.txt"

SENTENCES = {
    "p1.txt": "From 1 January 2027, the fee for Lotus Wallet in Thailand changes "
    "from 2.50% to 2.80%.",
    "p2.txt": "On 1 February 2027 the fee for Coral Pay in the Philippines goes "
    "from 2.00% to 2.20%.",
    "p3.txt": None,
    "p4.txt": "It is 12.50% from 01/03/2027, down from 13.00%.",
    "p5.txt": "The fee for Lotus QR in Thailand changes from 0.90% to 9.50% on "
    "1 February 2027.",
    "p6.txt": "The fixed fee for Palm Transfer in the Philippines rises from "
    "USD 0.20 to USD 0.25 per payment on 15 January 2027.",
}


def reply(sentence, channel, percent, fixed, starts_on):
    """A reply as the model writes it, with the numbers kept as their text."""
    return (
        f'{{"sentence": {json.dumps(sentence)}, '
        f'"channel": {json.dumps(channel or None)}, '
        f'"percent": {percent or "null"}, "fixed": {fixed or "null"}, '
        f'"starts_on": {json.dumps(starts_on or None)}}}'
    )


class FakeModel:
    """Answers each practice notice as answers.csv says."""

    def __init__(self, root):
        folder = root / PRACTICE
        with (folder / "answers.csv").open(encoding="utf-8", newline="") as file:
            answers = list(csv.DictReader(file))
        self.replies = {}
        for row in answers:
            name = row.pop("notice")
            notice = (folder / name).read_text(encoding="utf-8")
            self.replies[notice] = reply(SENTENCES[name], **row)
        self.asked = 0

    def __call__(self, prompt, notice, form):
        self.asked += 1
        return self.replies[notice]


@pytest.fixture
def demo(engine, test_url, root, monkeypatch, capsys):
    """The test database as `fees demo` leaves it, used from the repo root."""
    monkeypatch.setenv("FEES_DB", test_url.render_as_string(hide_password=False))
    monkeypatch.chdir(root)
    assert main(["demo", "--by", "edgar"], now=NOW) == 0
    capsys.readouterr()
    return engine


@pytest.fixture
def model(root):
    return FakeModel(root)


def read(model, *paths, now=NOW):
    return main(["read", *paths], now=now, ask=model)


def review(monkeypatch, *keys):
    """Run the review and answer its questions with these keys.

    A key may be a function, which runs while the program waits.
    """
    waiting = list(keys)

    def answer(prompt=""):
        print(prompt)
        key = waiting.pop(0)
        return key() if callable(key) else key

    monkeypatch.setattr(builtins, "input", answer)
    status = main(["review", "--by", "sam"], now=NOW)
    assert waiting == []
    return status


def rows(engine, query, **values):
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(query), values)]


def proposals(engine):
    return rows(engine, "SELECT id, notice, status FROM proposals ORDER BY id")


def fee_count(engine):
    return rows(engine, "SELECT count(*) FROM fee_versions")[0][0]


def open_transactions(engine):
    return rows(
        engine,
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
        "AND pid <> pg_backend_pid() AND state LIKE :state",
        state="idle in transaction%",
    )[0][0]


def load_lotus(tmp_path, row):
    path = tmp_path / "lotus.csv"
    path.write_text(
        f"Channel;Rate (%);Fixed (USD);Valid from\n{row}\n", encoding="utf-8"
    )
    assert main(["load", "lotus", str(path), "--by", "edgar"], now=NOW) == 0


def test_folder_gives_its_notices_by_name(tmp_path):
    for name in ["b.txt", "a.txt", "answers.csv"]:
        (tmp_path / name).write_text("x", encoding="utf-8")

    assert find_notices([tmp_path]) == [tmp_path / "a.txt", tmp_path / "b.txt"]


def test_read_of_the_practice_notices(demo, model, capsys):
    assert read(model, PRACTICE) == 0

    out = capsys.readouterr().out
    assert (
        "p1.txt: proposal 1, waiting\n"
        "  Lotus Wallet TH: 2.50% + 0.00 -> 2.80% + 0.00, from 2027-01-01\n"
    ) in out
    assert "p3.txt: proposal 3, stopped\n  no single fee change found\n" in out
    assert ("p5.txt: proposal 5, stopped\n  percent jumps from 0.90 to 9.50\n") in out
    assert ("  Palm Transfer PH: 1.20% + 0.20 -> 1.20% + 0.25, from 2027-01-15\n") in out
    assert [status for _, _, status in proposals(demo)] == [
        "waiting",
        "waiting",
        "stopped",
        "waiting",
        "stopped",
        "waiting",
    ]
    assert fee_count(demo) == 16


def test_proposal_keeps_what_was_read(demo, model):
    assert read(model, P1) == 0

    [row] = rows(
        demo,
        "SELECT p.notice, p.reply, p.model, c.channel_name, p.percent, p.fixed, "
        "p.valid_from, p.sentence, p.created_at, p.decided_by "
        "FROM proposals p JOIN channels c ON c.id = p.channel_id",
    )
    [expected_reply] = [r for r in model.replies.values() if "2.80" in r]
    assert row == (
        "p1.txt",
        expected_reply,
        "qwen3.5:4b",
        "Lotus Wallet TH",
        Decimal("2.80"),
        Decimal("0.00"),
        date(2027, 1, 1),
        SENTENCES["p1.txt"],
        NOW,
        None,
    )


def test_no_transaction_is_open_while_the_model_answers(demo, model):
    seen = []

    def ask(*arguments):
        seen.append(open_transactions(demo))
        return model(*arguments)

    assert read(ask, P1) == 0
    assert seen == [0]


def test_channel_without_a_fee_has_nothing_to_fill_in(demo, model, capsys):
    with demo.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM fee_versions WHERE channel_id = "
                "(SELECT id FROM channels WHERE channel_name = :name)"
            ),
            {"name": "Lotus Wallet TH"},
        )

    assert read(model, P1) == 0

    assert capsys.readouterr().out == "p1.txt: proposal 1, stopped\n  no new fee\n"


def test_reading_again_replaces_the_proposal(demo, model):
    assert read(model, P1) == 0
    assert read(model, P1) == 0

    assert proposals(demo) == [(1, "p1.txt", "waiting")]


def test_decided_proposal_is_not_replaced(demo, model, monkeypatch, capsys):
    assert read(model, P1) == 0
    assert review(monkeypatch, "r") == 0
    capsys.readouterr()

    assert read(model, P1) == 0

    assert capsys.readouterr().out == "p1.txt: proposal 1, refused\n"
    assert proposals(demo) == [(1, "p1.txt", "refused")]
    assert model.asked == 1


def test_review_shows_the_proposal(demo, model, monkeypatch, capsys):
    assert read(model, P1) == 0
    capsys.readouterr()

    assert review(monkeypatch, "s") == 0

    assert capsys.readouterr().out == (
        "proposal 1, from p1.txt\n"
        "  channel   Lotus Wallet TH\n"
        "  now       2.50% + 0.00, since 2026-11-15\n"
        "  new       2.80% + 0.00, from 2027-01-01\n"
        f"  sentence  {SENTENCES['p1.txt']}\n"
        "approve, refuse or skip? [a/r/s] \n"
    )


def test_approve_saves_the_fee(demo, model, monkeypatch):
    assert read(model, P1) == 0

    assert review(monkeypatch, "a") == 0

    assert rows(
        demo,
        "SELECT f.percent, f.valid_from, f.valid_to, f.source, f.entered_by, "
        "f.approved_by FROM fee_versions f JOIN channels c ON c.id = f.channel_id "
        "WHERE c.channel_name = :name AND f.valid_to IS NULL",
        name="Lotus Wallet TH",
    ) == [(Decimal("2.80"), date(2027, 1, 1), None, "p1.txt", "fees read", "sam")]
    assert rows(
        demo,
        "SELECT f.percent, f.valid_to FROM fee_versions f "
        "JOIN channels c ON c.id = f.channel_id "
        "WHERE c.channel_name = :name AND f.valid_from = :day",
        name="Lotus Wallet TH",
        day=date(2026, 11, 15),
    ) == [(Decimal("2.50"), date(2027, 1, 1))]
    assert fee_count(demo) == 17
    assert rows(demo, "SELECT status, decided_by, decided_at FROM proposals") == [
        ("approved", "sam", NOW)
    ]


def test_refuse_adds_no_fee(demo, model, monkeypatch):
    assert read(model, P1) == 0

    assert review(monkeypatch, "r") == 0

    assert proposals(demo) == [(1, "p1.txt", "refused")]
    assert fee_count(demo) == 16


def test_skip_goes_on_to_the_next(demo, model, monkeypatch):
    assert read(model, P1, P2) == 0

    assert review(monkeypatch, "s", "a") == 0

    assert proposals(demo) == [
        (1, "p1.txt", "waiting"),
        (2, "p2.txt", "approved"),
    ]
    assert fee_count(demo) == 17


@pytest.mark.parametrize("key, decision", [("a", "approved"), ("r", "refused")])
def test_review_says_what_was_decided(demo, model, monkeypatch, capsys, key, decision):
    assert read(model, P1, P2) == 0
    capsys.readouterr()

    assert review(monkeypatch, "s", key) == 0

    out = capsys.readouterr().out
    # A blank line comes before the next proposal, and none after the last one.
    assert "[a/r/s] \n\nproposal 2, from p2.txt\n" in out
    assert out.endswith(
        f"[a/r/s] \nProposal 2 Coral Pay PH fee change from 2.00% to 2.20% {decision}\n"
    )


def test_review_names_the_fixed_fee_when_it_changes(demo, model, monkeypatch, capsys):
    assert read(model, f"{PRACTICE}/p6.txt") == 0
    capsys.readouterr()

    assert review(monkeypatch, "a") == 0

    assert capsys.readouterr().out.endswith(
        "Proposal 1 Palm Transfer PH fee change "
        "from 1.20% + 0.20 to 1.20% + 0.25 approved\n"
    )


def test_no_transaction_is_open_while_waiting_for_a_person(demo, model, monkeypatch):
    assert read(model, P1, P2) == 0
    seen = []

    def approve():
        seen.append(open_transactions(demo))
        return "a"

    assert review(monkeypatch, approve, approve) == 0
    assert seen == [0, 0]


@pytest.mark.parametrize(
    "row, reason",
    [
        (
            "Lotus Wallet TH;2.60;0.00;01/02/2027",
            "starts 2027-01-01, not after the latest fee, which starts 2027-02-01",
        ),
        ("Lotus Wallet TH;2.80;0.00;01/01/2027", "this fee is already in"),
    ],
)
def test_fee_that_changed_since_the_proposal(
    demo, model, monkeypatch, tmp_path, capsys, row, reason
):
    assert read(model, P1) == 0
    load_lotus(tmp_path, row)
    capsys.readouterr()

    assert review(monkeypatch, "a") == 0

    assert f"not saved: {reason}\n" in capsys.readouterr().out
    assert proposals(demo) == [(1, "p1.txt", "waiting")]
    assert fee_count(demo) == 17


@pytest.mark.parametrize("key", ["a", "r"])
def test_somebody_else_decides_first(demo, model, monkeypatch, capsys, key):
    assert read(model, P1) == 0

    def decided_elsewhere():
        with demo.begin() as conn:
            conn.execute(
                text(
                    "UPDATE proposals SET status = 'refused', decided_by = :name, "
                    "decided_at = :at"
                ),
                {"name": "kim", "at": NOW},
            )
        return key

    assert review(monkeypatch, decided_elsewhere) == 0

    out = capsys.readouterr().out
    assert "not saved: somebody else has already decided\n" in out
    assert rows(demo, "SELECT status, decided_by FROM proposals") == [("refused", "kim")]
    assert fee_count(demo) == 16


def test_notice_read_again_while_it_is_shown(demo, model, monkeypatch, capsys):
    assert read(model, P1) == 0

    def read_again():
        assert read(model, P1, now=NOW + timedelta(minutes=1)) == 0
        return "a"

    assert review(monkeypatch, read_again) == 0

    out = capsys.readouterr().out
    assert "not saved: somebody else has already decided\n" in out
    assert proposals(demo) == [(1, "p1.txt", "waiting")]
    assert fee_count(demo) == 16


def test_model_that_cannot_be_reached(demo, monkeypatch, capsys):
    monkeypatch.setenv("FEES_MODEL_URL", "http://127.0.0.1:1/v1")

    assert main(["read", P1], now=NOW) == 1

    assert capsys.readouterr().err == (
        "fees: the model does not answer at http://127.0.0.1:1/v1. Is Ollama running?\n"
    )
    assert proposals(demo) == []
