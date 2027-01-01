import json
from datetime import date
from decimal import Decimal

import pytest

from fee_tracker.notice import (
    build_prompt,
    check_reply,
    fill_fee,
    find_warnings,
    judge_reply,
    make_form,
    parse_reply,
)
from fee_tracker.rules import Fee

CHANNELS = ["Lotus Wallet TH", "Lotus QR TH", "Coral Pay PH"]
FIELDS = ["sentence", "channel", "percent", "fixed", "starts_on"]
SENTENCE = (
    "From 1 January 2027, the fee for Lotus Wallet in Thailand changes "
    "from 2.50% to 2.80%."
)
NOTICE = f"Dear partner,\n\n{SENTENCE}\nNothing else changes.\n"
LATEST = Fee(Decimal("2.50"), Decimal("0.00"), date(2026, 11, 15))


def reply(
    sentence=SENTENCE,
    channel="Lotus Wallet TH",
    percent="2.80",
    fixed=None,
    starts_on="2027-01-01",
):
    """A reply as the model writes it, with the numbers kept as their text."""
    return (
        f'{{"sentence": {json.dumps(sentence)}, "channel": {json.dumps(channel)}, '
        f'"percent": {percent or "null"}, "fixed": {fixed or "null"}, '
        f'"starts_on": {json.dumps(starts_on)}}}'
    )


def answer(**values):
    defaults = {
        "sentence": None,
        "channel": "Lotus Wallet TH",
        "percent": None,
        "fixed": None,
        "starts_on": date(2027, 1, 1),
    }
    return make_form(CHANNELS).model_validate(defaults | values)


def test_form_keeps_the_order_of_the_fields():
    assert list(make_form(CHANNELS).model_fields) == FIELDS


def test_prompt_names_the_channels():
    prompt = build_prompt("One of: {channel}", CHANNELS)

    assert prompt == "One of: Lotus Wallet TH, Lotus QR TH, Coral Pay PH"


def test_numbers_of_a_reply_are_decimals_made_from_the_text():
    parsed = parse_reply(reply(fixed="0.10"), make_form(CHANNELS))

    assert isinstance(parsed.percent, Decimal)
    assert (str(parsed.percent), str(parsed.fixed)) == ("2.80", "0.10")
    assert parsed.starts_on == date(2027, 1, 1)


@pytest.mark.parametrize(
    "text, reason",
    [
        ("not json", "the reply does not fit the form"),
        (reply(percent='"abc"'), "the reply does not fit the form: percent"),
        (reply(channel="Nope Pay"), "the reply does not fit the form: channel"),
        (reply(starts_on="2027-02-30"), "the reply does not fit the form: starts_on"),
    ],
)
def test_reply_that_does_not_fit_the_form(text, reason):
    assert parse_reply(text, make_form(CHANNELS)) == [reason]


def test_empty_reply_is_the_only_reason():
    empty = answer(channel=None, sentence="not there", starts_on=date(2030, 1, 1))

    assert check_reply(empty, NOTICE) == ["no single fee change found"]


@pytest.mark.parametrize(
    "values, reasons",
    [
        ({"channel": None, "percent": Decimal("2.80")}, ["no channel"]),
        ({"percent": Decimal("2.80"), "starts_on": None}, ["no start date"]),
        ({}, ["no new fee"]),
        (
            {"channel": None, "fixed": Decimal("0.10"), "starts_on": None},
            ["no channel", "no start date", "0.10 dollars is not in the notice"],
        ),
    ],
)
def test_every_column_needs_an_entry(values, reasons):
    assert check_reply(answer(**values), NOTICE) == reasons


def test_every_value_that_is_not_in_the_notice_is_listed():
    wrong = answer(
        sentence="The fee goes up.",
        percent=Decimal("28.00"),
        fixed=Decimal("0.10"),
        starts_on=date(2027, 1, 10),
    )

    assert check_reply(wrong, NOTICE) == [
        "the sentence is not in the notice",
        "28.00% is not in the notice",
        "0.10 dollars is not in the notice",
        "2027-01-10 is not in the notice",
    ]


def test_line_breaks_and_double_spaces_do_not_count():
    notice = NOTICE.replace("the fee for ", "the  fee\nfor ")
    right = answer(sentence=SENTENCE, percent=Decimal("2.80"))

    assert check_reply(right, notice) == []


@pytest.mark.parametrize("written", ["2.8%", "2.80 %", "2.8 percent", "2.80 percent"])
def test_percent_before_a_sign_or_the_word(written):
    notice = f"Lotus Wallet: it is {written} from 1 January 2027."

    assert check_reply(answer(percent=Decimal("2.80")), notice) == []


@pytest.mark.parametrize("written", ["12.8%", "2.80 dollars", "USD 2.80"])
def test_percent_that_is_not_written_as_one(written):
    notice = f"Lotus Wallet: it is {written} from 1 January 2027."

    assert check_reply(answer(percent=Decimal("2.80")), notice) == [
        "2.80% is not in the notice"
    ]


@pytest.mark.parametrize("written", ["USD 0.25", "$0.25", "$ 0.25"])
def test_fixed_fee_after_usd_or_a_dollar_sign(written):
    notice = f"Lotus Wallet: it is {written} from 1 January 2027."

    assert check_reply(answer(fixed=Decimal("0.25")), notice) == []


@pytest.mark.parametrize(
    "written",
    ["1 January 2027", "1 Jan 2027", "January 1, 2027", "01/01/2027", "2027-01-01"],
)
def test_ways_to_write_the_date(written):
    notice = f"Lotus Wallet: it is 2.80% from {written}."

    assert check_reply(answer(percent=Decimal("2.80")), notice) == []


def test_date_is_not_found_inside_another_date():
    notice = "Lotus Wallet: it is 2.80% from 11 January 2027."

    assert check_reply(answer(percent=Decimal("2.80")), notice) == [
        "2027-01-01 is not in the notice"
    ]


def test_null_values_come_from_the_latest_fee():
    latest = Fee(Decimal("1.20"), Decimal("0.20"), date(2026, 1, 1))

    new = fill_fee(answer(fixed=Decimal("0.25")), latest)

    assert new == Fee(Decimal("1.20"), Decimal("0.25"), date(2027, 1, 1))


def test_null_value_without_a_latest_fee():
    assert fill_fee(answer(percent=Decimal("2.80")), None) == ["no new fee"]


def test_no_warning_for_the_latest_and_the_new_percentage():
    new = Fee(Decimal("2.80"), Decimal("0.00"), date(2027, 1, 1))

    assert find_warnings(NOTICE, new, LATEST) == []


def test_warning_for_another_percentage():
    new = Fee(Decimal("2.80"), Decimal("0.00"), date(2027, 1, 1))
    latest = Fee(Decimal("2.40"), Decimal("0.00"), date(2026, 1, 1))

    assert find_warnings(NOTICE, new, latest) == [
        "the notice also names 2.50%; read it in full"
    ]


def judge(text, notice=NOTICE, latest=LATEST):
    latest_fees = dict.fromkeys(CHANNELS) | {"Lotus Wallet TH": latest}
    return judge_reply(text, notice, make_form(CHANNELS), latest_fees)


def test_reply_that_passes_every_check_is_waiting():
    judgement = judge(reply())

    assert judgement.status == "waiting"
    assert judgement.channel == "Lotus Wallet TH"
    assert judgement.fee == Fee(Decimal("2.80"), Decimal("0.00"), date(2027, 1, 1))
    assert judgement.sentence == SENTENCE
    assert (judgement.reasons, judgement.warnings) == ([], [])


def test_group_2_stops_a_reply():
    later = Fee(Decimal("2.50"), Decimal("0.00"), date(2027, 2, 1))

    judgement = judge(reply(), latest=later)

    assert judgement.status == "stopped"
    assert judgement.reasons == [
        "starts 2027-01-01, not after the latest fee, which starts 2027-02-01"
    ]


def test_group_2_runs_only_when_nothing_else_failed():
    later = Fee(Decimal("2.50"), Decimal("0.00"), date(2027, 2, 1))

    judgement = judge(reply(percent="28.00"), latest=later)

    assert judgement.status == "stopped"
    assert judgement.reasons == ["28.00% is not in the notice"]


# p2 is about Coral Pay. The fees are the latest ones after `fees demo`.
@pytest.mark.parametrize(
    "channel, latest, name",
    [
        (
            "Reef Mobile PH",
            Fee(Decimal("13.00"), Decimal("0.05"), date(2026, 11, 1)),
            "Reef Mobile",
        ),
        (
            "Palm Transfer PH",
            Fee(Decimal("1.20"), Decimal("0.20"), date(2026, 1, 1)),
            "Palm Transfer",
        ),
    ],
)
def test_channel_that_the_notice_does_not_name(root, channel, latest, name):
    path = root / "data" / "notices" / "practice" / "p2.txt"
    notice = path.read_text(encoding="utf-8")
    # The reply of the model for p2, apart from the channel.
    text = reply(
        sentence="On 1 February 2027 the fee for Coral Pay in the Philippines "
        "goes from 2.00% to 2.20%",
        channel=channel,
        percent="2.20",
        fixed="0.05",
        starts_on="2027-02-01",
    )

    judgement = judge_reply(text, notice, make_form([channel]), {channel: latest})

    assert judgement.status == "stopped"
    assert judgement.reasons == [f"{name} is not in the notice"]
