"""Rows for untracked intervals, their status, and merging edited rows back into the entries."""

from datetime import UTC, datetime, timedelta

import pytest

from aw_report.timeclock import Entry, Row, build_rows, merge, row_problem

BASE = datetime(2026, 12, 7, 9, 0, 0, tzinfo=UTC)


def at(seconds: int, microsecond: int = 0) -> datetime:
    return BASE + timedelta(seconds=seconds, microseconds=microsecond)


def entry(start: int, end: int, account: str = "Climb", description: str = "") -> Entry:
    return Entry(at(start), at(end), account, description)


def test_an_interval_becomes_a_row_with_no_entry():
    [row] = build_rows([(at(0), at(60))], [])
    assert (row.start, row.end, row.status) == (at(0), at(60), "empty")
    assert row.entry() is None


def test_the_span_is_rounded_inward_to_whole_seconds():
    [row] = build_rows([(at(0, 400_000), at(60, 600_000))], [])
    assert (row.start, row.end) == (at(1), at(60))


def test_an_interval_shorter_than_a_second_after_rounding_has_no_row():
    assert build_rows([(at(0, 100_000), at(0, 900_000))], []) == []


def test_rows_are_in_time_order():
    rows = build_rows([(at(120), at(180)), (at(0), at(60))], [])
    assert [r.start for r in rows] == [at(0), at(120)]


def test_an_entry_with_the_same_span_is_the_row_original():
    [row] = build_rows([(at(0), at(60))], [entry(0, 60, "Climb", "Visit")])
    assert row.original == entry(0, 60, "Climb", "Visit")
    assert (row.account, row.description) == ("Climb", "Visit")
    assert row.status == "unchanged"


def test_an_entry_that_only_partly_overlaps_locks_the_row():
    [row] = build_rows([(at(0), at(60))], [entry(30, 90)])
    assert row.locked is True
    assert row.status == "locked"
    assert row.entry() is None


def test_an_entry_elsewhere_does_not_touch_the_row():
    [row] = build_rows([(at(0), at(60))], [entry(120, 180)])
    assert row.locked is False
    assert row.status == "empty"


@pytest.mark.parametrize(
    "row, status",
    [
        (Row(at(0), at(60)), "empty"),
        (Row(at(0), at(60), account="Climb"), "new"),
        (
            Row(
                at(0), at(60), original=entry(0, 60, "Climb", "V"), account="Climb", description="V"
            ),
            "unchanged",
        ),
        (Row(at(0), at(60), original=entry(0, 60, "Climb", "V"), account="Office"), "changed"),
        (Row(at(0), at(60), original=entry(0, 60, "Climb", "V")), "removed"),
        (Row(at(0), at(60), account="Climb", locked=True), "locked"),
    ],
)
def test_the_status_of_a_row(row, status):
    assert row.status == status


def test_a_row_produces_an_entry_only_when_it_has_an_account():
    row = Row(at(0), at(60), account="Climb", description="Visit")
    assert row.entry() == entry(0, 60, "Climb", "Visit")


def test_a_row_problem_needs_an_account_for_a_description():
    assert row_problem(Row(at(0), at(60), description="Visit")) == (
        "a description needs an account"
    )


def test_a_row_problem_reports_a_bad_account_or_description():
    assert row_problem(Row(at(0), at(60), account="Climb  Higuera")) is not None
    assert row_problem(Row(at(0), at(60), account="Climb", description="a\nb")) is not None


def test_a_valid_row_and_a_locked_row_have_no_problem():
    assert row_problem(Row(at(0), at(60), account="Climb", description="Visit")) is None
    assert row_problem(Row(at(0), at(60), description="Visit", locked=True)) is None
    assert row_problem(Row(at(0), at(60))) is None


def test_merge_adds_the_new_entries_and_keeps_the_others_in_order():
    rows = [
        Row(at(0), at(60), account="Climb"),
        Row(at(120), at(180), account="Office", description="Desk"),
    ]
    other = entry(300, 360, "Tracked")
    merged = merge(rows, [other])
    assert merged == [
        entry(0, 60, "Climb"),
        entry(120, 180, "Office", "Desk"),
        other,
    ]


def test_merge_replaces_an_edited_entry_and_drops_a_removed_one():
    edited = Row(at(0), at(60), original=entry(0, 60, "Climb"), account="Office")
    removed = Row(at(120), at(180), original=entry(120, 180, "Desk"))
    merged = merge([edited, removed], [entry(0, 60, "Climb"), entry(120, 180, "Desk")])
    assert merged == [entry(0, 60, "Office")]


def test_merge_keeps_the_entry_of_a_locked_row():
    locked = Row(at(0), at(60), locked=True)
    partial = entry(30, 90, "Other")
    assert merge([locked], [partial]) == [partial]


def test_merge_refuses_a_row_that_cannot_be_saved():
    with pytest.raises(ValueError, match="needs an account"):
        merge([Row(at(0), at(60), description="Visit")], [])


def test_merge_of_unchanged_rows_gives_back_the_entries():
    entries = [entry(0, 60, "Climb", "Visit")]
    rows = build_rows([(at(0), at(60))], entries)
    assert merge(rows, entries) == entries


def test_merge_with_timedelta_spans_matches_exact_entries():
    span = timedelta(seconds=60)
    rows = build_rows([(at(0), at(0) + span)], [entry(0, 60, "Climb")])
    assert rows[0].original is not None
