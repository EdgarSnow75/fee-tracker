"""The checks on a row. Nothing here reads a file, the database or the clock."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

CENT = Decimal("0.01")
# Plain digits only: Decimal alone would also take NaN, 1e3 and 1_000.
NUMBER = re.compile(r"-?\d+(\.\d+)?", re.ASCII)


@dataclass(frozen=True)
class SourceFormat:
    """How one source writes its file."""

    delimiter: str
    channel: str
    percent: str
    fixed: str
    start: str
    date_format: str
    percent_suffix: str = ""
    # Places to move the decimal point to get percent and dollars.
    percent_shift: int = 0
    fixed_shift: int = 0

    @property
    def columns(self) -> tuple[str, str, str, str]:
        return (self.channel, self.percent, self.fixed, self.start)


SOURCES = {
    "maple": SourceFormat(
        delimiter=",",
        channel="method",
        percent="rate",
        fixed="fixed_fee",
        start="effective",
        date_format="%Y-%m-%d",
        percent_shift=2,  # a fraction
    ),
    "lotus": SourceFormat(
        delimiter=";",
        channel="Channel",
        percent="Rate (%)",
        fixed="Fixed (USD)",
        start="Valid from",
        date_format="%d/%m/%Y",
    ),
    "reef": SourceFormat(
        delimiter=",",
        channel="Service",
        percent="Share kept",
        fixed="Fixed (cents)",
        start="Starts",
        date_format="%d %b %Y",
        percent_suffix="%",
        fixed_shift=-2,  # cents
    ),
    "our_sheet": SourceFormat(
        delimiter=",",
        channel="channel",
        percent="percent",
        fixed="fixed",
        start="from",
        date_format="%Y-%m-%d",
    ),
}


@dataclass(frozen=True)
class Fee:
    percent: Decimal
    fixed: Decimal
    valid_from: date


@dataclass(frozen=True)
class ParsedRow:
    channel: str
    fee: Fee


@dataclass(frozen=True)
class Verdict:
    status: Literal["saved", "known", "refused"]
    reason: str | None = None


def parse_row(
    source: str, cells: dict[str, str], channels: set[str]
) -> ParsedRow | list[str]:
    """Run check group 1.

    Returns the converted row, or the reasons of every check that failed.
    """
    form = SOURCES[source]
    channel, percent_text, fixed_text, start_text = (
        cells[column].strip() for column in form.columns
    )
    reasons = []

    if channel not in channels:
        reasons.append(f"unknown channel: {channel}")

    percent = _number(percent_text, form.percent_suffix, form.percent_shift)
    if not percent_text:
        reasons.append("percent is missing")
    elif percent is None:
        reasons.append(f"percent is not a number: {percent_text}")

    fixed = _number(fixed_text, "", form.fixed_shift)
    if not fixed_text:
        reasons.append("fixed fee is missing")
    elif fixed is None:
        reasons.append(f"fixed fee is not a number: {fixed_text}")

    valid_from = _date(start_text, form.date_format)
    if not start_text:
        reasons.append("start date is missing")
    elif valid_from is None:
        reasons.append(f"start date is not a date: {start_text}")

    if reasons:
        return reasons
    return ParsedRow(channel, Fee(percent, fixed, valid_from))


def check_fee(new: Fee, known: list[Fee], latest: Fee | None) -> Verdict:
    """Run check group 2 and stop at the first check that fails.

    known holds every fee of the channel, latest is the one with no end date.
    """
    if new in known:
        return Verdict("known")
    reason = _refusal(new, latest)
    if reason:
        return Verdict("refused", reason)
    return Verdict("saved")


def cost_of(amount: Decimal, fee: Fee) -> Decimal:
    """What a payment of this amount costs, rounded half up to cents."""
    cost = amount * fee.percent / 100 + fee.fixed
    return cost.quantize(CENT, rounding=ROUND_HALF_UP)


def _refusal(new: Fee, latest: Fee | None) -> str | None:
    if not 0 <= new.percent <= 100:
        return f"percent is out of range: {_show(new.percent)}"
    if _has_more_than_two_decimals(new.percent):
        return f"percent has more than two decimals: {_show(new.percent)}"
    if new.fixed < 0:
        return f"fixed fee is negative: {_show(new.fixed)}"
    if _has_more_than_two_decimals(new.fixed):
        return f"fixed fee has more than two decimals: {_show(new.fixed)}"
    if latest is None:
        return None
    if new.valid_from <= latest.valid_from:
        return (
            f"starts {new.valid_from}, not after the latest fee, "
            f"which starts {latest.valid_from}"
        )
    if (new.percent, new.fixed) == (latest.percent, latest.fixed):
        return (
            f"nothing changes: the fee is already "
            f"{_show(latest.percent)}% + {_show(latest.fixed)}"
        )
    if new.percent > latest.percent * 2 or new.percent * 2 < latest.percent:
        return f"percent jumps from {_show(latest.percent)} to {_show(new.percent)}"
    return None


def _number(text: str, suffix: str, shift: int) -> Decimal | None:
    """The number in a cell with its decimal point moved, or None."""
    number = text.removesuffix(suffix)
    if not text.endswith(suffix) or not NUMBER.fullmatch(number):
        return None
    # Built from the parts, because arithmetic would round very long numbers.
    sign, digits, exponent = Decimal(number).as_tuple()
    return Decimal((sign, digits, exponent + shift))


def _date(text: str, date_format: str) -> date | None:
    try:
        return datetime.strptime(text, date_format).date()
    except ValueError:
        return None


def _has_more_than_two_decimals(value: Decimal) -> bool:
    """Zeroes at the end do not count."""
    _, digits, exponent = value.as_tuple()
    return exponent < -2 and any(digits[exponent + 2 :])


def _show(value: Decimal) -> str:
    """Two decimals, or all of them if rounding would hide some."""
    if _has_more_than_two_decimals(value):
        return f"{value:f}".rstrip("0")
    return f"{value:.2f}"
