"""The form and the checks on a reply. Nothing here reads a file, the database
or the clock.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    WithJsonSchema,
    create_model,
)

from fee_tracker.rules import Fee, check_fee, show

# A plain number in the schema: pydantic's own for a Decimal has a regex in it.
Number = Annotated[
    Decimal | None,
    WithJsonSchema({"anyOf": [{"type": "number"}, {"type": "null"}]}),
]
NOT_THE_FORM = "the reply does not fit the form"

# The lookbehinds keep "2.8%" from being found inside "12.8%" or "1,002.8%".
PERCENT = re.compile(
    r"(?<![\d.])(?<!\d,)(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.ASCII | re.IGNORECASE
)
# The lookahead keeps "USD 1,000" from being read as 1.
DOLLARS = re.compile(
    r"(?:\bUSD|\$)\s*(\d+(?:\.\d+)?)(?!\d|[.,]\d)", re.ASCII | re.IGNORECASE
)
# Spelled out here, because strftime would follow the language of the computer.
MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class Judgement:
    status: Literal["waiting", "stopped"]
    channel: str | None
    fee: Fee | None
    sentence: str | None
    reasons: list[str]
    warnings: list[str]


def make_form(channels: list[str]) -> type[BaseModel]:
    """The form with the fields sentence, channel, percent, fixed, starts_on."""
    return create_model(
        "Form",
        __config__=ConfigDict(extra="forbid"),
        sentence=(str | None, ...),
        channel=(Literal[tuple(channels)] | None, ...),
        percent=(Number, ...),
        fixed=(Number, ...),
        starts_on=(date | None, ...),
    )


def build_prompt(template: str, channels: list[str]) -> str:
    """The prompt text with the names of the channels filled in."""
    return template.replace("{channel}", ", ".join(channels))


def parse_reply(reply: str, form: type[BaseModel]) -> BaseModel | list[str]:
    """The filled form, or the reason why the reply does not fit it."""
    try:
        # parse_float: a number goes from its text to Decimal, never to float.
        values = json.loads(reply, parse_float=Decimal)
    except (ValueError, RecursionError):
        return [NOT_THE_FORM]
    if not isinstance(values, dict):
        return [NOT_THE_FORM]
    try:
        return form.model_validate(values)
    except ValidationError as error:
        fields = dict.fromkeys(str(detail["loc"][0]) for detail in error.errors())
        return [f"{NOT_THE_FORM}: {', '.join(fields)}"]


def check_reply(answer: BaseModel, notice: str) -> list[str]:
    """Every reason why the answer does not hold up against the notice."""
    if answer.channel is None and answer.percent is None and answer.fixed is None:
        return ["no single fee change found"]
    reasons = []
    if answer.channel is None:
        reasons.append("no channel")
    if answer.starts_on is None:
        reasons.append("no start date")
    if answer.percent is None and answer.fixed is None:
        reasons.append("no new fee")

    if answer.channel is not None:
        # "Reef Mobile PH" is looked up as "Reef Mobile", without the country.
        name = answer.channel.rsplit(" ", 1)[0]
        if not _names_text(notice, name):
            reasons.append(f"{name} is not in the notice")
    if answer.sentence is not None:
        sentence = _one_line(answer.sentence)
        if not sentence or sentence not in _one_line(notice):
            reasons.append("the sentence is not in the notice")
    if answer.percent is not None and answer.percent not in _percentages(notice):
        reasons.append(f"{show(answer.percent)}% is not in the notice")
    if answer.fixed is not None and answer.fixed not in _dollars(notice):
        reasons.append(f"{show(answer.fixed)} dollars is not in the notice")
    if answer.starts_on is not None and not _names_date(notice, answer.starts_on):
        reasons.append(f"{answer.starts_on} is not in the notice")
    return reasons


def fill_fee(answer: BaseModel, latest: Fee | None) -> Fee | list[str]:
    """The new fee, with a null percentage or fixed fee taken from the latest one."""
    percent, fixed = answer.percent, answer.fixed
    if latest is not None:
        percent = latest.percent if percent is None else percent
        fixed = latest.fixed if fixed is None else fixed
    if percent is None or fixed is None:
        return ["no new fee"]
    return Fee(percent, fixed, answer.starts_on)


def find_warnings(notice: str, new: Fee, latest: Fee | None) -> list[str]:
    """A warning for each percentage that is neither the latest nor the new one."""
    expected = {new.percent} if latest is None else {new.percent, latest.percent}
    others = dict.fromkeys(p for p in _percentages(notice) if p not in expected)
    return [f"the notice also names {show(p)}%; read it in full" for p in others]


def judge_reply(
    reply: str,
    notice: str,
    form: type[BaseModel],
    latest_fees: dict[str, Fee | None],
) -> Judgement:
    """Run every check on a reply and say whether it is waiting or stopped."""
    answer = parse_reply(reply, form)
    if isinstance(answer, list):
        return _stopped(answer)
    reasons = check_reply(answer, notice)
    if reasons:
        return _stopped(reasons)

    latest = latest_fees.get(answer.channel)
    fee = fill_fee(answer, latest)
    if isinstance(fee, list):
        return _stopped(fee)
    # No known fees: group 2 without "We do not have it yet".
    verdict = check_fee(fee, [], latest)
    if verdict.status == "refused":
        return _stopped([verdict.reason])
    warnings = find_warnings(notice, fee, latest)
    return Judgement("waiting", answer.channel, fee, answer.sentence, [], warnings)


def _stopped(reasons: list[str]) -> Judgement:
    return Judgement("stopped", None, None, None, reasons, [])


def _one_line(text: str) -> str:
    """Line breaks and double spaces do not count."""
    return " ".join(text.split())


def _percentages(notice: str) -> list[Decimal]:
    return [Decimal(number) for number in PERCENT.findall(notice)]


def _dollars(notice: str) -> list[Decimal]:
    return [Decimal(number) for number in DOLLARS.findall(notice)]


def _names_date(notice: str, day: date) -> bool:
    month = MONTHS[day.month - 1]
    spellings = [
        f"{day.day} {month} {day.year}",
        f"{day.day} {month[:3]} {day.year}",
        f"{month} {day.day}, {day.year}",
        f"{day.day:02}/{day.month:02}/{day.year}",
        day.isoformat(),
    ]
    return any(_names_text(notice, spelling) for spelling in spellings)


def _names_text(notice: str, words: str) -> bool:
    """As whole words. Capital letters, line breaks and double spaces do not count."""
    found = re.search(
        rf"(?<!\w){re.escape(words)}(?!\w)", _one_line(notice), re.IGNORECASE
    )
    return found is not None
