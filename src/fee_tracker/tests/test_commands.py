from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from fee_tracker.cli import main

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

REPORTS = [
    (
        "maple.csv: 6 rows read, 4 saved, 0 already known, 2 refused\n"
        "  line 5: starts 2026-03-01, not after the latest fee, which starts 2026-06-01\n"
        "  line 6: percent is out of range: 280.00\n"
    ),
    (
        "lotus.csv: 9 rows read, 5 saved, 1 already known, 3 refused\n"
        "  line 6: percent is not a number: n/a\n"
        "  line 7: unknown channel: Lotus Pay Later TH\n"
        "  line 8: percent jumps from 1.90 to 19.00\n"
    ),
    (
        "reef.csv: 7 rows read, 4 saved, 0 already known, 3 refused\n"
        "  line 5: percent is missing\n"
        "  line 6: fixed fee is negative: -0.05\n"
        "  line 7: start date is not a date: 31 Sep 2026\n"
    ),
]

TABLE = """\
channel            percent  fixed  since       10.00 costs
Coral Pay PH          2.00   0.05  2026-12-01         0.25
Lotus QR TH           0.90   0.00  2026-01-01         0.09
Lotus Wallet MY       1.90   0.05  2026-07-01         0.24
Lotus Wallet TH       2.50   0.00  2026-11-15         0.25
Maple Card SG         2.80   0.15  2026-10-01         0.43
Maple Card TH         3.20   0.10  2026-06-01         0.42
Palm Transfer ID      1.00   0.25  2026-01-01         0.35
Palm Transfer PH      1.20   0.20  2026-01-01         0.32
Reef Mobile ID       11.50   0.00  2026-05-01         1.15
Reef Mobile PH       13.00   0.05  2026-11-01         1.35
"""


@pytest.fixture
def fees_db(engine, test_url, root, monkeypatch):
    """Point the commands at the test database and run them from the repo root."""
    monkeypatch.setenv("FEES_DB", test_url.render_as_string(hide_password=False))
    monkeypatch.chdir(root)
    return engine


def run_demo(engine, capsys):
    assert main(["demo", "--by", "edgar"]) == 0
    capsys.readouterr()
    return engine


def line_of(output, channel):
    [line] = [line for line in output.splitlines() if line.startswith(channel)]
    return line.split()[len(channel.split()) :]


def test_demo_reports_every_source(fees_db, capsys):
    assert main(["demo", "--by", "edgar"]) == 0

    out = capsys.readouterr().out
    positions = [out.index(report) for report in REPORTS]
    assert positions == sorted(positions)


def test_demo_empties_the_tables_first(fees_db, capsys):
    demo = run_demo(fees_db, capsys)
    assert main(["demo", "--by", "sam"]) == 0

    out = capsys.readouterr().out
    assert all(report in out for report in REPORTS)
    with demo.connect() as conn:
        names = conn.scalars(text("SELECT DISTINCT entered_by FROM fee_versions"))
        assert names.all() == ["sam"]


def test_demo_without_the_data_files_changes_nothing(
    fees_db, tmp_path, monkeypatch, capsys
):
    demo = run_demo(fees_db, capsys)
    monkeypatch.chdir(tmp_path)

    assert main(["demo", "--by", "sam"]) == 1

    assert capsys.readouterr().err.startswith("fees: ")
    with demo.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM fee_versions")) == 16


def test_list_shows_every_channel(fees_db, capsys):
    run_demo(fees_db, capsys)
    assert main(["list", "--on", "2026-12-29"]) == 0

    assert capsys.readouterr().out == TABLE


def test_list_uses_today_without_on(fees_db, capsys):
    run_demo(fees_db, capsys)
    assert main(["list"], today=date(2026, 12, 29)) == 0

    assert capsys.readouterr().out == TABLE


@pytest.mark.parametrize(
    "day, expected",
    [
        ("2026-06-30", ["1.80", "0.05", "2026-01-01", "0.23"]),
        ("2026-07-01", ["1.90", "0.05", "2026-07-01", "0.24"]),
        ("2025-12-31", ["no", "fee"]),
    ],
)
def test_list_shows_the_fee_of_that_day(fees_db, capsys, day, expected):
    run_demo(fees_db, capsys)
    assert main(["list", "--on", day]) == 0

    assert line_of(capsys.readouterr().out, "Lotus Wallet MY") == expected


def test_history_shows_the_oldest_first(fees_db, capsys):
    run_demo(fees_db, capsys)
    assert main(["history", "Lotus Wallet MY"]) == 0

    assert capsys.readouterr().out == (
        "Lotus Wallet MY\n"
        "  2026-01-01 to 2026-07-01      1.80% + 0.05  "
        "lotus.csv line 3, entered by edgar\n"
        "  2026-07-01 to further notice  1.90% + 0.05  "
        "lotus.csv line 5, entered by edgar\n"
    )


def test_history_shows_who_approved(fees_db, capsys):
    demo = run_demo(fees_db, capsys)
    with demo.begin() as conn:
        conn.execute(
            text("UPDATE fee_versions SET approved_by = :name WHERE source = :source"),
            {"name": "sam", "source": "lotus.csv line 5"},
        )

    assert main(["history", "Lotus Wallet MY"]) == 0

    first, second = capsys.readouterr().out.splitlines()[1:]
    assert first.endswith("entered by edgar")
    assert second.endswith("lotus.csv line 5, entered by edgar, approved by sam")


def test_history_of_a_channel_without_a_fee(fees_db, capsys):
    run_demo(fees_db, capsys)
    assert main(["history", "Coral Pay PH"]) == 0

    assert (
        capsys.readouterr().out
        == "Coral Pay PH\n  2026-12-01 to further notice  2.00% + 0.05  our_sheet.csv line 4, entered by edgar\n"
    )


def test_history_of_an_unknown_channel_fails(fees_db, capsys):
    run_demo(fees_db, capsys)
    assert main(["history", "Nope"]) == 1

    assert capsys.readouterr().err == "fees: unknown channel: Nope\n"


def test_load_loads_one_file(fees_db, capsys):
    path = "data/files/lotus.csv"

    assert main(["load", "lotus", path, "--by", "sam"], now=NOW) == 0

    assert capsys.readouterr().out == REPORTS[1]
    with fees_db.connect() as conn:
        rows = conn.execute(
            text("SELECT DISTINCT entered_by, entered_at FROM fee_versions")
        )
        assert rows.all() == [("sam", NOW)]


def test_load_names_the_missing_column(fees_db, tmp_path, capsys):
    path = tmp_path / "lotus.csv"
    path.write_text("Channel;Rate (%);Fixed (USD)\n", encoding="utf-8")

    assert main(["load", "lotus", str(path), "--by", "edgar"]) == 1

    assert capsys.readouterr().err == "fees: lotus.csv: no column named Valid from\n"


def test_load_of_a_missing_file_fails(fees_db, tmp_path, capsys):
    path = tmp_path / "lotus.csv"

    assert main(["load", "lotus", str(path), "--by", "edgar"]) == 1

    assert capsys.readouterr().err.startswith("fees: ")


@pytest.mark.parametrize(
    "argv, message",
    [
        (["list", "--on", "tomorrow"], "argument --on"),
        (["load", "lotus", "data/files/lotus.csv"], "required: --by"),
        (["demo"], "required: --by"),
        (["load", "palm", "x.csv", "--by", "edgar"], "argument SOURCE"),
    ],
)
def test_bad_arguments_exit_with_2(fees_db, capsys, argv, message):
    with pytest.raises(SystemExit) as exit_info:
        main(argv)

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err
