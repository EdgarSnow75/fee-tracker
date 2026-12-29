from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError

from fee_tracker.loader import LoadError, add_channels, load_file, read_rows

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
LOTUS_HEADER = "Channel;Rate (%);Fixed (USD);Valid from\n"
MAPLE_LINE_5 = "starts 2026-03-01, not after the latest fee, which starts 2026-06-01"


def write_lotus(folder, *rows, header=LOTUS_HEADER):
    path = folder / "lotus.csv"
    path.write_text(header + "".join(f"{row}\n" for row in rows), encoding="utf-8")
    return path


def fetch(engine, sql):
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(sql)).mappings()]


def fee_versions(engine):
    return fetch(engine, "SELECT * FROM fee_versions ORDER BY id")


def refused_rows(engine):
    return fetch(engine, "SELECT * FROM refused_rows ORDER BY file, line")


def test_read_rows_keeps_the_line_and_the_content(root):
    rows = read_rows("lotus", root / "data" / "files" / "lotus.csv")

    assert len(rows) == 9
    assert rows[0].line == 2
    assert rows[0].content == "Lotus Wallet TH;1.50;0.00;01/01/2026"
    assert rows[0].cells == {
        "Channel": "Lotus Wallet TH",
        "Rate (%)": "1.50",
        "Fixed (USD)": "0.00",
        "Valid from": "01/01/2026",
    }


def test_read_rows_names_the_missing_column(tmp_path):
    path = write_lotus(tmp_path, header="Channel;Rate (%);Fixed (USD)\n")

    with pytest.raises(LoadError) as error:
        read_rows("lotus", path)

    assert str(error.value) == "lotus.csv: no column named Valid from"


def test_add_channels_adds_every_channel(engine, root):
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM channels"))

        assert add_channels(conn, root / "data" / "channels.csv") == 10

    assert len(fetch(engine, "SELECT * FROM channels")) == 10


@pytest.mark.parametrize(
    "source, rows_read, saved, already_known, refused",
    [
        (
            "maple",
            6,
            4,
            0,
            [
                (5, MAPLE_LINE_5),
                (6, "percent is out of range: 280.00"),
            ],
        ),
        (
            "lotus",
            9,
            5,
            1,
            [
                (6, "percent is not a number: n/a"),
                (7, "unknown channel: Lotus Pay Later TH"),
                (8, "percent jumps from 1.90 to 19.00"),
            ],
        ),
        (
            "reef",
            7,
            4,
            0,
            [
                (5, "percent is missing"),
                (6, "fixed fee is negative: -0.05"),
                (7, "start date is not a date: 31 Sep 2026"),
            ],
        ),
        ("our_sheet", 3, 3, 0, []),
    ],
)
def test_load_file_sorts_every_row(
    engine, root, source, rows_read, saved, already_known, refused
):
    path = root / "data" / "files" / f"{source}.csv"

    report = load_file(engine, source, path, "edgar", NOW)

    assert report.file == f"{source}.csv"
    assert report.rows_read == rows_read
    assert report.saved == saved
    assert report.already_known == already_known
    assert report.refused == refused
    assert saved + already_known + len(refused) == rows_read
    assert len(fee_versions(engine)) == saved
    assert [(row["line"], row["reason"]) for row in refused_rows(engine)] == refused


def test_load_file_keeps_what_was_refused(engine, tmp_path):
    line = "Lotus Wallet TH;n/a;0.00;31/09/2026"

    load_file(engine, "lotus", write_lotus(tmp_path, line), "edgar", NOW)

    [row] = refused_rows(engine)
    assert row["file"] == "lotus.csv"
    assert row["line"] == 2
    assert row["content"] == line
    assert row["reason"] == (
        "percent is not a number: n/a; start date is not a date: 31/09/2026"
    )
    assert row["seen_at"] == NOW


def test_loading_the_same_file_again_adds_nothing(engine, root):
    path = root / "data" / "files" / "lotus.csv"
    load_file(engine, "lotus", path, "edgar", NOW)
    before = fee_versions(engine)

    report = load_file(engine, "lotus", path, "edgar", NOW)

    assert (report.saved, report.already_known, len(report.refused)) == (0, 6, 3)
    assert fee_versions(engine) == before
    assert len(refused_rows(engine)) == 3


def test_loading_a_file_keeps_the_refused_rows_of_other_files(engine, root):
    files = root / "data" / "files"
    load_file(engine, "lotus", files / "lotus.csv", "edgar", NOW)
    load_file(engine, "reef", files / "reef.csv", "edgar", NOW)

    names = [row["file"] for row in refused_rows(engine)]

    assert names == ["lotus.csv"] * 3 + ["reef.csv"] * 3


def test_a_new_fee_only_closes_the_old_one(engine, tmp_path):
    first = write_lotus(tmp_path, "Lotus Wallet TH;1.50;0.00;01/01/2026")
    load_file(engine, "lotus", first, "edgar", NOW)
    [old] = fee_versions(engine)
    second = write_lotus(tmp_path, "Lotus Wallet TH;1.60;0.00;01/07/2026")

    load_file(engine, "lotus", second, "sam", NOW)

    closed, new = fee_versions(engine)
    assert closed == old | {"valid_to": date(2026, 7, 1)}
    assert new["valid_from"] == date(2026, 7, 1)
    assert new["valid_to"] is None


def test_a_saved_fee_records_where_it_came_from(engine, tmp_path):
    path = write_lotus(tmp_path, "", "Lotus Wallet TH;1.50;0.05;01/01/2026")

    load_file(engine, "lotus", path, "sam", NOW)

    [row] = fee_versions(engine)
    assert row["percent"] == Decimal("1.50")
    assert row["fixed"] == Decimal("0.05")
    assert row["source"] == "lotus.csv line 3"
    assert row["entered_by"] == "sam"
    assert row["entered_at"] == NOW
    assert row["approved_by"] is None


def test_a_file_with_a_missing_column_changes_nothing(engine, tmp_path):
    good = write_lotus(tmp_path, "Lotus Wallet TH;n/a;0.00;01/01/2026")
    load_file(engine, "lotus", good, "edgar", NOW)
    before = refused_rows(engine)
    bad = write_lotus(
        tmp_path,
        "Lotus Wallet TH;1.50;0.00",
        header="Channel;Rate (%);Fixed (USD)\n",
    )

    with pytest.raises(LoadError):
        load_file(engine, "lotus", bad, "edgar", NOW)

    assert fee_versions(engine) == []
    assert refused_rows(engine) == before


def test_a_failure_partway_saves_nothing(engine, tmp_path):
    first = write_lotus(tmp_path, "Lotus Wallet TH;n/a;0.00;01/01/2026")
    load_file(engine, "lotus", first, "edgar", NOW)
    before = refused_rows(engine)
    # The last fixed fee does not fit its column, so the database raises.
    second = write_lotus(
        tmp_path,
        "Lotus Wallet TH;1.50;0.00;01/01/2026",
        "Lotus Wallet MY;n/a;0.00;01/01/2026",
        "Lotus QR TH;1.00;10000.00;01/01/2026",
    )

    with pytest.raises(DataError):
        load_file(engine, "lotus", second, "edgar", NOW)

    assert fee_versions(engine) == []
    assert refused_rows(engine) == before
