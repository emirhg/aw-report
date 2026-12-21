"""The span counters: the totals of the timesheet rules, used by the TOTALS table."""

from datetime import UTC, datetime, timedelta
from io import StringIO
from contextlib import redirect_stdout

from aw_report.pipeline.processors import ProductivityBreakdown
from aw_report.pipeline.report_render import print_totals_table
from aw_report.pipeline.timesheet_render import Counters, MachineSlot, span_counters

DAY1 = datetime(2026, 11, 2, tzinfo=UTC)
DAY2 = datetime(2026, 11, 3, tzinfo=UTC)


def at(day: datetime, hours: float) -> datetime:
    return day + timedelta(hours=hours)


def piece(day, start, end, afk=False, events=True, known=True) -> MachineSlot:
    return MachineSlot(
        start=at(day, start),
        end=at(day, end),
        has_events=events,
        has_afk_state=known,
        afk=afk,
        inactive=afk or not events,
    )


def totals(machine, end=DAY2) -> Counters:
    return span_counters(machine, DAY1, end, 0, UTC, mode="day")


def test_active_is_tracked_without_an_afk_event_and_inactive_is_the_rest():
    machine = [
        piece(DAY1, 9, 10),  # events, not AFK
        piece(DAY1, 10, 11, afk=True),  # events, AFK
        piece(DAY1, 11, 12, events=False),  # the gap
    ]
    result = totals(machine)
    assert result.wall == 3 * 3600
    assert result.tracked == 2 * 3600
    assert result.active == 3600
    assert result.afk_events == 3600
    assert result.untracked == 3600
    assert result.inactive == 2 * 3600  # the AFK hour and the gap
    assert result.active + result.inactive == result.wall


def test_without_the_afk_source_active_is_unknown_and_inactive_is_untracked():
    machine = [piece(DAY1, 9, 10, known=False), piece(DAY1, 11, 12, known=False)]
    result = totals(machine)
    assert result.active is None
    assert result.afk_events is None
    assert result.inactive == result.untracked == 3600


def test_wall_clock_is_the_sum_of_the_days_spans_not_the_span_of_the_whole_range():
    machine = [piece(DAY1, 9, 10), piece(DAY2, 9, 10)]
    result = totals(machine)
    assert result.wall == 2 * 3600  # the night between the days is not wall clock
    assert result.tracked == 2 * 3600
    assert result.untracked == 0


def test_a_filtered_out_task_leaves_tracked_and_active():
    machine = [
        MachineSlot(
            start=at(DAY1, 9),
            end=at(DAY1, 10),
            has_events=True,
            has_afk_state=True,
            project="Climb",
            title="Visit",
            task_key="a",
        ),
        piece(DAY1, 10, 11),
    ]
    result = span_counters(
        machine, DAY1, DAY2, 0, UTC, mode="day", keep=lambda project, task: project != "Climb"
    )
    assert result.tracked == 3600
    assert result.active == 3600
    assert result.wall == 2 * 3600


def test_the_table_marks_the_rows_that_feed_tracked():
    buffer = StringIO()
    counters = Counters(
        wall=3 * 3600, tracked=2 * 3600, untracked=3600, inactive=2 * 3600, active=3600
    )
    with redirect_stdout(buffer):
        print_totals_table(counters, None)
    lines = buffer.getvalue().splitlines()
    assert lines[0].split() == ["Wall", "Clock", "Tracked"]
    marked = [line.split()[0] for line in lines if line.rstrip().endswith("*")]
    assert marked == ["Active", "AFK"]
    assert lines[-1].split() == ["Total", "03:00:00", "02:00:00"]


def test_the_table_without_afk_shows_dashes_for_the_active_rows():
    buffer = StringIO()
    counters = Counters(wall=3600, tracked=3600, untracked=0, inactive=0, active=None)
    with redirect_stdout(buffer):
        print_totals_table(counters, None)
    rows = {line.split()[0]: line.split() for line in buffer.getvalue().splitlines()[1:5]}
    assert rows["Active"] == ["Active", "--", "--"]
    assert rows["AFK"] == ["AFK", "events", "--", "--"]


def test_the_productivity_split_is_a_tree_under_active_and_afk_events():
    buffer = StringIO()
    counters = Counters(
        wall=3 * 3600, tracked=2 * 3600, untracked=3600, inactive=2 * 3600, active=3600
    )
    productivity = ProductivityBreakdown(
        active_productive=timedelta(minutes=20),
        active_unproductive=timedelta(minutes=10),
        active_undefined=timedelta(minutes=30),
        afk_productive=timedelta(0),
        afk_unproductive=timedelta(0),
        afk_undefined=timedelta(hours=1),
    )
    with redirect_stdout(buffer):
        print_totals_table(counters, productivity)
    rows = [line.split() for line in buffer.getvalue().splitlines()[1:]]
    labels = [row[0] if row[0] != "AFK" else "AFK events" for row in rows]
    assert labels == [
        "Active",
        "Productive",
        "Unproductive",
        "Undefined",
        "Inactive",
        "AFK events",
        "Productive",
        "Unproductive",
        "Undefined",
        "Untracked",
        "Total",
    ]
    assert rows[1][1:3] == ["00:20:00", "00:20:00"]
    assert rows[8][1:3] == ["01:00:00", "01:00:00"]
