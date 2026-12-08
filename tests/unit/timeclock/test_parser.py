"""Parsing of timeclock text: accepted syntax, comments, and every validation error."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from aw_report.timeclock import Entry, TimeclockError, parse_timeclock

LOCAL = timezone(timedelta(hours=-6))  # UTC-6, the report zone of the project's examples


def local(*args: int) -> datetime:
    return datetime(*args, tzinfo=LOCAL)


def test_a_pair_gives_an_entry_with_account_and_description():
    text = "i 2026-12-07 09:00:00  Climb:Higuera  Site visit\no 2026-12-07 10:30:00\n"
    assert parse_timeclock(text, LOCAL) == [
        Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 10, 30), "Climb:Higuera", "Site visit")
    ]


def test_the_description_may_be_missing_and_seconds_may_be_left_out():
    text = "i 2026-12-07 09:00  Climb\no 2026-12-07 09:30\n"
    assert parse_timeclock(text, LOCAL) == [
        Entry(local(2026, 12, 7, 9), local(2026, 12, 7, 9, 30), "Climb", "")
    ]


def test_a_tab_or_two_spaces_separate_the_account_from_the_description():
    text = "i 2026-12-07 09:00:00\tClimb\tSite visit, with a tab\no 2026-12-07 09:30:00\n"
    [entry] = parse_timeclock(text, LOCAL)
    assert (entry.account, entry.description) == ("Climb", "Site visit, with a tab")


def test_the_description_keeps_its_inner_double_spaces():
    text = "i 2026-12-07 09:00:00  Climb  Visit  on  site\no 2026-12-07 09:30:00\n"
    [entry] = parse_timeclock(text, LOCAL)
    assert entry.description == "Visit  on  site"


def test_slashes_are_accepted_as_date_separators():
    text = "i 2026/12/07 09:00:00  Climb\no 2026/12/07 09:30:00\n"
    [entry] = parse_timeclock(text, LOCAL)
    assert entry.start == local(2026, 12, 7, 9)


def test_blank_lines_and_comments_are_skipped():
    text = "\n# header\n; another comment\n* star comment\n\n" + (
        "i 2026-12-07 09:00:00  Climb\no 2026-12-07 09:30:00\n\n"
    )
    assert len(parse_timeclock(text, LOCAL)) == 1


def test_the_times_are_local_to_the_given_zone():
    text = "i 2026-12-07 09:00:00  Climb\no 2026-12-07 09:30:00\n"
    [entry] = parse_timeclock(text, UTC)
    assert entry.start == datetime(2026, 12, 7, 9, tzinfo=UTC)


def test_entries_are_returned_in_file_order_and_may_be_out_of_order_in_time():
    text = (
        "i 2026-12-07 13:00:00  B\no 2026-12-07 14:00:00\n"
        "i 2026-12-07 09:00:00  A\no 2026-12-07 10:00:00\n"
    )
    assert [e.account for e in parse_timeclock(text, LOCAL)] == ["B", "A"]


@pytest.mark.parametrize(
    "text, line, fragment",
    [
        ("x 2026-12-07 09:00:00  Climb\n", 1, "unknown directive 'x'"),
        ("i 2026-12-07\n", 1, "expected a date and a time"),
        ("i tomorrow 09:00\n", 1, "expected a date and a time"),
        ("i 2026-13-07 09:00:00  Climb\n", 1, "invalid date or time"),
        ("i 2026-12-07 25:00:00  Climb\n", 1, "invalid date or time"),
        ("i 2026-12-07 09:00:00\no 2026-12-07 09:30:00\n", 1, "needs an account"),
        ("o 2026-12-07 09:30:00\n", 1, "'o' without a matching 'i'"),
        (
            "i 2026-12-07 09:00:00  Climb\ni 2026-12-07 10:00:00  Climb\n",
            2,
            "'i' while the entry of line 1 is still open",
        ),
        ("i 2026-12-07 09:00:00  Climb\no 2026-12-07 09:00:00\n", 2, "not after the check-in"),
        ("i 2026-12-07 09:00:00  Climb\n", 1, "unclosed 'i' entry"),
    ],
)
def test_each_problem_names_its_line(text, line, fragment):
    with pytest.raises(TimeclockError) as caught:
        parse_timeclock(text, LOCAL)
    assert caught.value.line == line
    assert fragment in str(caught.value)


def test_overlapping_entries_are_rejected_with_their_times():
    text = (
        "i 2026-12-07 09:00:00  A\no 2026-12-07 10:00:00\n"
        "i 2026-12-07 09:30:00  B\no 2026-12-07 11:00:00\n"
    )
    with pytest.raises(TimeclockError, match="overlaps the entry starting 2026-12-07 09:00:00"):
        parse_timeclock(text, LOCAL)


def test_a_timeclock_error_without_a_line_has_no_line_prefix():
    error = TimeclockError("plain")
    assert error.line is None
    assert str(error) == "plain"
