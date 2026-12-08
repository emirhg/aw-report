"""Writing timeclock text: the exact format, round trips, and entries that cannot be written."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from aw_report.timeclock import Entry, TimeclockError, format_timeclock, parse_timeclock
from aw_report.timeclock.writer import account_problem, description_problem

LOCAL = timezone(timedelta(hours=-6))


def local(*args: int) -> datetime:
    return datetime(*args, tzinfo=LOCAL)


def test_the_written_format_is_the_hledger_pair_layout():
    entries = [
        Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 10, 30), "Climb.Higuera", "Visit"),
        Entry(local(2026, 12, 7, 12), local(2026, 12, 7, 12, 15), "Climb.Higuera", ""),
    ]
    assert format_timeclock(entries, LOCAL) == (
        "i 2026-12-07 09:00:00  Climb.Higuera  Visit\n"
        "o 2026-12-07 10:30:00\n"
        "i 2026-12-07 12:00:00  Climb.Higuera\n"
        "o 2026-12-07 12:15:00\n"
    )


def test_entries_are_written_in_start_order():
    later = Entry(local(2026, 12, 7, 13), local(2026, 12, 7, 14), "B")
    earlier = Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 10), "A")
    text = format_timeclock([later, earlier], LOCAL)
    assert text.index(" A\n") < text.index(" B\n")


def test_no_entries_give_empty_text():
    assert format_timeclock([], LOCAL) == ""


def test_times_are_written_in_the_given_zone():
    entry = Entry(
        datetime(2026, 12, 7, 15, tzinfo=UTC),
        datetime(2026, 12, 7, 16, tzinfo=UTC),
        "A",
    )
    assert format_timeclock([entry], LOCAL).startswith("i 2026-12-07 09:00:00  A\n")


def test_a_round_trip_gives_back_the_same_entries():
    entries = [
        Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 10, 30), "Climb.Higuera", "Visit, site"),
        Entry(local(2026, 12, 7, 11), local(2026, 12, 7, 11, 5), "Office", ""),
    ]
    assert parse_timeclock(format_timeclock(entries, LOCAL), LOCAL) == entries


@pytest.mark.parametrize(
    "account, problem",
    [
        ("", "an account is required"),
        ("   ", "an account is required"),
        (" Climb", "must not start or end with spaces"),
        ("Climb  Higuera", "must not contain two spaces"),
        ("Climb\tHiguera", "must not contain two spaces"),
        ("Climb\nHiguera", "must not contain two spaces"),
    ],
)
def test_account_problems(account, problem):
    assert problem in (account_problem(account) or "")


def test_a_valid_account_has_no_problem():
    assert account_problem("Climb.Higuera") is None


def test_description_problems():
    assert description_problem("line\nbreak") is not None
    assert description_problem("tab\there") is not None
    assert description_problem("plain text  with two spaces") is None


def test_an_entry_that_cannot_be_written_is_an_error():
    bad = Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 10), "Climb  Higuera")
    with pytest.raises(TimeclockError, match="cannot write 'Climb  Higuera'"):
        format_timeclock([bad], LOCAL)
