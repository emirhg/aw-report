"""The report side of the timeclock tagging: untracked intervals and entries clipped to them."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from aw_report.core.filtering import NO_TASK
from aw_report.core.report_slot import ReportTimelineSlot
from aw_report.pipeline.untracked import account_to_project, tagged_events, untracked_intervals
from aw_report.timeclock import Entry

BASE = datetime(2026, 12, 7, 9, 0, 0, tzinfo=UTC)


def at(hours: float) -> datetime:
    return BASE + timedelta(hours=hours)


def slot(start: float, end: float, afk_state=None, task=None) -> ReportTimelineSlot:
    return ReportTimelineSlot(
        start=at(start),
        end=at(end),
        duration=timedelta(hours=end - start),
        afk_state=afk_state,
        task_event=task,
    )


def test_an_account_becomes_a_dotted_project_name():
    assert account_to_project("Climb:Higuera:Site") == "Climb.Higuera.Site"
    assert account_to_project("Office") == "Office"


def test_only_untracked_slots_without_a_task_are_intervals():
    slots = [
        slot(0, 1, "untracked"),
        slot(1, 2, "not-afk"),
        slot(2, 3, "afk"),
        slot(3, 4, "untracked", task=SimpleNamespace(project="Climb")),
        slot(4, 5, None),
    ]
    assert untracked_intervals(slots) == [(at(0), at(1))]


def test_touching_and_overlapping_untracked_slots_are_one_interval():
    slots = [slot(2, 3, "untracked"), slot(0, 1, "untracked"), slot(1, 2, "untracked")]
    assert untracked_intervals(slots) == [(at(0), at(3))]


def test_separate_untracked_slots_stay_separate_and_sorted():
    slots = [slot(4, 5, "untracked"), slot(0, 1, "untracked")]
    assert untracked_intervals(slots) == [(at(0), at(1)), (at(4), at(5))]


def test_no_untracked_slots_give_no_intervals():
    assert untracked_intervals([slot(0, 1, "not-afk")]) == []


def test_an_entry_inside_an_interval_becomes_one_event_with_project_and_task():
    events = tagged_events([Entry(at(0.5), at(0.75), "Climb:Higuera", "Visit")], [(at(0), at(1))])
    [event] = events
    assert event.timestamp == at(0.5)
    assert event.duration == timedelta(minutes=15)
    assert event.data == {"project": "Climb.Higuera", "title": "Visit"}


def test_an_entry_without_a_description_is_the_no_task_title():
    [event] = tagged_events([Entry(at(0), at(1), "Office")], [(at(0), at(2))])
    assert event.data["title"] == NO_TASK


def test_an_entry_is_clipped_to_each_interval_it_crosses():
    entry = Entry(at(0.5), at(3), "Climb", "Visit")
    events = tagged_events([entry], [(at(0), at(1)), (at(2), at(4))])
    assert [(e.timestamp, e.duration) for e in events] == [
        (at(0.5), timedelta(hours=0.5)),
        (at(2), timedelta(hours=1)),
    ]


def test_time_outside_the_untracked_intervals_is_ignored():
    entry = Entry(at(5), at(6), "Climb", "Visit")
    assert tagged_events([entry], [(at(0), at(1))]) == []


def test_an_entry_touching_an_interval_only_at_its_edge_gives_nothing():
    entry = Entry(at(1), at(2), "Climb", "Visit")
    assert tagged_events([entry], [(at(0), at(1))]) == []


def test_no_entries_give_no_events():
    assert tagged_events([], [(at(0), at(1))]) == []
