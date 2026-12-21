"""The span counters: the totals of the timesheet rules, used by the TOTALS table."""

from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO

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


def _table(counters: Counters, productivity=None) -> list[list[str]]:
    buffer = StringIO()
    with redirect_stdout(buffer):
        print_totals_table(counters, productivity)
    return [line.split() for line in buffer.getvalue().splitlines()]


def _seconds(text: str) -> int:
    hours, minutes, seconds = (int(part) for part in text.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def test_the_table_has_one_column_per_dimension_and_rows_for_the_parts():
    counters = Counters(
        wall=3 * 3600, tracked=2 * 3600, untracked=3600, inactive=2 * 3600, active=3600
    )
    productivity = ProductivityBreakdown(
        active_productive=timedelta(minutes=20),
        active_unproductive=timedelta(minutes=10),
    )
    rows = _table(counters, productivity)
    assert rows[0] == ["Wall", "Clock", "Tracked", "Productive", "Unproductive", "Undefined"]
    assert [row[0] for row in rows[1:]] == ["Active", "Inactive", "AFK", "Untracked", "Total"]
    assert rows[1][1:] == ["01:00:00", "01:00:00", "00:20:00", "00:10:00", "00:30:00"]
    assert rows[2][1:] == ["02:00:00", "--", "--", "--", "--"]  # Inactive: no tracked split
    assert rows[5][1:] == ["03:00:00", "02:00:00", "00:20:00", "00:10:00", "01:30:00"]


def test_productive_unproductive_and_undefined_add_up_to_tracked_on_every_tracked_row():
    counters = Counters(
        wall=3 * 3600, tracked=2 * 3600, untracked=3600, inactive=2 * 3600, active=3600
    )
    productivity = ProductivityBreakdown(
        active_productive=timedelta(minutes=20),
        active_unproductive=timedelta(minutes=10),
        afk_productive=timedelta(minutes=5),
        afk_unproductive=timedelta(minutes=15),
    )
    rows = _table(counters, productivity)
    for row in (rows[1], rows[3], rows[5]):  # Active, AFK events, Total
        tracked, productive, unproductive, undefined = (_seconds(v) for v in row[-4:])
        assert productive + unproductive + undefined == tracked


def test_the_table_without_afk_shows_dashes_for_the_active_rows():
    counters = Counters(wall=3600, tracked=3600, untracked=0, inactive=0, active=None)
    rows = _table(counters, None)
    assert rows[1] == ["Active", "--", "--"]
    assert rows[2] == ["Inactive", "00:00:00", "--"]
    assert rows[3] == ["AFK", "events", "--", "--"]


def test_the_table_without_productivity_has_no_split_columns():
    counters = Counters(wall=3600, tracked=3600, untracked=0, inactive=0, active=3600)
    rows = _table(counters, None)
    assert rows[0] == ["Wall", "Clock", "Tracked"]


def test_a_tracked_row_without_afk_has_no_split():
    buffer = StringIO()
    counters = Counters(wall=3600, tracked=3600, untracked=0, inactive=0, active=None)
    productivity = ProductivityBreakdown()
    with redirect_stdout(buffer):
        print_totals_table(counters, productivity)
    rows = [line.split() for line in buffer.getvalue().splitlines()]
    assert rows[1] == ["Active", "--", "--", "--", "--", "--"]


def test_fit_to_total_puts_the_whole_target_in_undefined_when_no_parts_have_time():
    from aw_report.pipeline.processors import _fit_to_total

    parts = {"productive": timedelta(0), "unproductive": timedelta(0), "undefined": timedelta(0)}
    fitted = _fit_to_total(parts, timedelta(minutes=30))
    assert fitted == {
        "productive": timedelta(0),
        "unproductive": timedelta(0),
        "undefined": timedelta(minutes=30),
    }
