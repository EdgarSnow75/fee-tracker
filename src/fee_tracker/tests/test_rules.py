from datetime import date
from decimal import Decimal

import pytest

from fee_tracker.rules import Fee, ParsedRow, Verdict, check_fee, cost_of, parse_row

CHANNELS = {"Maple Card TH", "Lotus Wallet TH", "Reef Mobile PH"}
COLUMNS = {
    "maple": ("method", "rate", "fixed_fee", "effective"),
    "lotus": ("Channel", "Rate (%)", "Fixed (USD)", "Valid from"),
    "reef": ("Service", "Share kept", "Fixed (cents)", "Starts"),
}
GOOD = {
    "maple": ("Maple Card TH", "0.0300", "0.10", "2026-01-01"),
    "lotus": ("Lotus Wallet TH", "1.50", "0.05", "01/07/2026"),
    "reef": ("Reef Mobile PH", "11.5%", "5", "1 Nov 2026"),
}


def cells(source, **changes):
    """A good row of the source, with some values replaced."""
    names = ("channel", "percent", "fixed", "start")
    values = dict(zip(names, GOOD[source])) | changes
    return dict(zip(COLUMNS[source], (values[name] for name in names)))


def fee(percent, fixed="0.00", start="2026-07-01"):
    return Fee(Decimal(percent), Decimal(fixed), date.fromisoformat(start))


LATEST = fee("2.50", "0.00", "2026-06-01")


@pytest.mark.parametrize(
    "source, expected",
    [
        ("maple", ParsedRow("Maple Card TH", fee("3", "0.10", "2026-01-01"))),
        ("lotus", ParsedRow("Lotus Wallet TH", fee("1.50", "0.05", "2026-07-01"))),
        ("reef", ParsedRow("Reef Mobile PH", fee("11.5", "0.05", "2026-11-01"))),
    ],
)
def test_parse_row_converts_each_source(source, expected):
    row = parse_row(source, cells(source), CHANNELS)

    assert row == expected
    assert isinstance(row.fee.percent, Decimal)
    assert isinstance(row.fee.fixed, Decimal)


@pytest.mark.parametrize(
    "source, changes, reason",
    [
        (
            "lotus",
            {"channel": "Lotus Pay Later TH"},
            "unknown channel: Lotus Pay Later TH",
        ),
        ("lotus", {"percent": ""}, "percent is missing"),
        ("reef", {"percent": ""}, "percent is missing"),
        ("lotus", {"percent": "n/a"}, "percent is not a number: n/a"),
        ("lotus", {"percent": "NaN"}, "percent is not a number: NaN"),
        ("lotus", {"percent": "Infinity"}, "percent is not a number: Infinity"),
        ("lotus", {"percent": "1e3"}, "percent is not a number: 1e3"),
        ("lotus", {"percent": "1_000"}, "percent is not a number: 1_000"),
        ("reef", {"percent": "12"}, "percent is not a number: 12"),
        ("lotus", {"fixed": ""}, "fixed fee is missing"),
        ("lotus", {"fixed": "x"}, "fixed fee is not a number: x"),
        ("lotus", {"start": ""}, "start date is missing"),
        ("reef", {"start": "31 Sep 2026"}, "start date is not a date: 31 Sep 2026"),
        ("lotus", {"start": "2026-07-01"}, "start date is not a date: 2026-07-01"),
        ("maple", {"start": "01/07/2026"}, "start date is not a date: 01/07/2026"),
    ],
)
def test_parse_row_gives_the_reason(source, changes, reason):
    assert parse_row(source, cells(source, **changes), CHANNELS) == [reason]


def test_parse_row_gives_all_four_reasons_in_order():
    row = cells("reef", channel="Nope", percent="n/a", fixed="", start="31 Sep 2026")

    assert parse_row("reef", row, CHANNELS) == [
        "unknown channel: Nope",
        "percent is not a number: n/a",
        "fixed fee is missing",
        "start date is not a date: 31 Sep 2026",
    ]


def test_parse_row_leaves_the_ranges_to_group_two():
    row = parse_row("maple", cells("maple", percent="2.80"), CHANNELS)

    assert row.fee.percent == Decimal(280)


@pytest.mark.parametrize(
    "new, known, latest",
    [
        (fee("3.00"), [LATEST], LATEST),
        (fee("3.00"), [], None),
        (fee("0"), [], None),
        (fee("100"), [], None),
        (fee("3.0000", "0.0000"), [], None),
        (fee("2.50", "0.05"), [LATEST], LATEST),
        (fee("5.00"), [LATEST], LATEST),
        (fee("1.25"), [LATEST], LATEST),
    ],
)
def test_check_fee_saves(new, known, latest):
    assert check_fee(new, known, latest) == Verdict("saved")


@pytest.mark.parametrize(
    "new",
    [
        LATEST,
        # An older fee that starts before the latest one.
        fee("2.00", "0.00", "2026-01-01"),
    ],
)
def test_check_fee_knows_a_fee_we_already_have(new):
    known = [fee("2.00", "0.00", "2026-01-01"), LATEST]

    assert check_fee(new, known, LATEST) == Verdict("known")


@pytest.mark.parametrize(
    "new, reason",
    [
        (fee("280"), "percent is out of range: 280.00"),
        (fee("100.01"), "percent is out of range: 100.01"),
        (fee("-1"), "percent is out of range: -1.00"),
        (fee("3.005"), "percent has more than two decimals: 3.005"),
        (fee("3.00", "-0.05"), "fixed fee is negative: -0.05"),
        (fee("3.00", "0.005"), "fixed fee has more than two decimals: 0.005"),
        (
            fee("3.00", "0.00", "2026-03-01"),
            "starts 2026-03-01, not after the latest fee, which starts 2026-06-01",
        ),
        (
            fee("3.00", "0.00", "2026-06-01"),
            "starts 2026-06-01, not after the latest fee, which starts 2026-06-01",
        ),
        (fee("2.50"), "nothing changes: the fee is already 2.50% + 0.00"),
        (fee("5.01"), "percent jumps from 2.50 to 5.01"),
        (fee("1.24"), "percent jumps from 2.50 to 1.24"),
        # Only the first failed check is given.
        (fee("280", "-0.05", "2026-03-01"), "percent is out of range: 280.00"),
        (fee("3.00", "-0.05", "2026-03-01"), "fixed fee is negative: -0.05"),
    ],
)
def test_check_fee_refuses(new, reason):
    assert check_fee(new, [LATEST], LATEST) == Verdict("refused", reason)


@pytest.mark.parametrize(
    "percent, fixed, cost",
    [
        ("1.90", "0.05", "0.24"),
        ("0.90", "0.00", "0.09"),
        ("1.25", "0.00", "0.13"),  # half a cent goes up
        ("11.50", "0.00", "1.15"),
    ],
)
def test_cost_of_rounds_half_up_to_cents(percent, fixed, cost):
    result = cost_of(Decimal("10.00"), fee(percent, fixed))

    assert isinstance(result, Decimal)
    assert str(result) == cost
