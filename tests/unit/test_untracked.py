"""The report side of the timeclock tagging: inactive intervals, and the entries applied to the
inactive pieces of the timesheet."""

from datetime import UTC, datetime, timedelta

from aw_report.core.filtering import NO_TASK
from aw_report.core.report_slot import ReportTimelineSlot
from aw_report.pipeline.timesheet_render import MachineSlot
from aw_report.pipeline.untracked import account_to_project, apply_timeclock, inactive_intervals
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


def piece(start: float, end: float, afk: bool = False, **kwargs) -> MachineSlot:
    """A machine piece with events; ``afk`` marks an AFK event, which makes it inactive."""
    fields = {"has_events": True, "has_afk_state": True, **kwargs}
    fields.setdefault("inactive", afk or not fields["has_events"])
    return MachineSlot(start=at(start), end=at(end), afk=afk, **fields)


def entry(start: float, end: float, account: str = "Climb:Higuera", text: str = "") -> Entry:
    return Entry(start=at(start), end=at(end), account=account, description=text)


def test_an_account_becomes_a_dotted_project_name():
    assert account_to_project("Climb:Higuera:Site") == "Climb.Higuera.Site"
    assert account_to_project("Office") == "Office"


def test_inactive_intervals_are_the_afk_and_gap_slots_whatever_the_task():
    task = object()
    slots = [
        slot(0, 1, "untracked"),
        slot(1, 2, "not-afk"),
        slot(2, 3, "afk"),
        slot(3, 4, "untracked", task=task),
        slot(4, 5, None),
    ]
    assert inactive_intervals(slots) == [(at(0), at(1)), (at(2), at(4))]


def test_touching_afk_and_gap_slots_are_one_interval():
    assert inactive_intervals([slot(0, 1, "afk"), slot(1, 3, "untracked")]) == [(at(0), at(3))]


def test_no_inactive_slot_means_no_interval():
    assert inactive_intervals([slot(0, 1, "not-afk")]) == []


def test_an_entry_inside_an_inactive_piece_takes_it_over():
    machine = [piece(0, 2, afk=True, project="Office", title="Review", task_key="t")]
    pieces = apply_timeclock(machine, [entry(0.5, 1.0, text="Visit")])
    assert [(p.start, p.end) for p in pieces] == [
        (at(0), at(0.5)),
        (at(0.5), at(1)),
        (at(1), at(2)),
    ]
    before, inside, after = pieces
    # outside the entry the piece keeps its task and its events
    assert (before.project, before.title, before.task_key, before.has_events) == (
        "Office",
        "Review",
        "t",
        True,
    )
    assert after.task_key == "t" and after.has_events and not after.tagged
    # inside the entry the time is tagged: no events, the entry's names
    assert inside.tagged and not inside.has_events and not inside.afk
    assert (inside.project, inside.title) == ("Climb.Higuera", "Visit")


def test_an_entry_without_a_description_is_no_task():
    machine = [piece(0, 1, afk=True)]
    [tagged] = apply_timeclock(machine, [entry(0, 1, text="")])
    assert tagged.title == NO_TASK


def test_an_entry_inside_a_gap_piece_takes_it_over():
    gap = piece(0, 2, has_events=False)
    pieces = apply_timeclock([gap], [entry(0.5, 1.5, text="Visit")])
    assert [p.tagged for p in pieces] == [False, True, False]
    assert sum((p.end - p.start).total_seconds() for p in pieces) == 2 * 3600


def test_a_tracked_piece_is_never_split():
    active = piece(0, 2)
    assert apply_timeclock([active], [entry(0.5, 1.5)]) == [active]


def test_an_entry_outside_the_inactive_piece_changes_nothing():
    machine = [piece(0, 1, afk=True)]
    assert apply_timeclock(machine, [entry(5, 6)]) == machine


def test_several_entries_inside_one_piece_each_take_their_own_part():
    machine = [piece(0, 3, afk=True)]
    pieces = apply_timeclock(
        machine, [entry(0.5, 1, "Climb:A", "one"), entry(2, 2.5, "Office", "two")]
    )
    tagged = [(p.project, p.title, p.task_key) for p in pieces if p.tagged]
    assert tagged == [
        ("Climb.A", "one", ("entry", 0)),
        ("Office", "two", ("entry", 1)),
    ]
    assert sum((p.end - p.start).total_seconds() for p in pieces) == 3 * 3600
