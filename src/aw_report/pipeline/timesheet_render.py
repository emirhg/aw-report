"""Text timesheet report: check-in, check-out, tracked, active, untracked and inactive time.

Check-in, check-out and the wall clock come from the machine pieces: the timeslots of the selected
sources, clipped to each period. The definitions (any read source, not a fixed bucket):
- Tracked: time with an event (task, timeclock entry, or any other read source's event).
- Untracked: the wall clock without Tracked.
- Active: tracked time without an AFK event. Needs the afk source; "--" without it.
- Inactive: untracked time plus AFK-event time. Without the afk source it is the untracked time.
The per-task table is the primary task of each slot, clipped to each period, so overlapping tasks
count once. See CLAUDE.md section 6.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from itertools import accumulate
from typing import Literal

from aw_report.core.event import Event
from aw_report.core.filtering import NO_PROJECT, NO_TASK
from aw_report.core.period import day_boundary, next_bucket_start
from aw_report.core.report_slot import ReportTimelineSlot
from aw_report.utils.formatting import display_width, ljust_display

Mode = Literal["day", "week", "month", "year"]
# minutes (default), seconds (--seconds) or nanoseconds (--nanoseconds, one value per line)
Precision = Literal["minutes", "seconds", "nanoseconds"]

DEFAULT_WIDTH = 78  # the width used when the output is not a terminal (pipes, files)
MIN_PROJECT = 12  # narrowest project column before a name wraps
MIN_TITLE = 16  # narrowest title column before a task name wraps
CONTINUATION = "  "  # indent of a wrapped line, under the line it continues
TABLE_MARGIN = 4  # the table keeps a right margin as wide as its left indent
# Hours column: HH:MM (6), HH:MM:SS (9), HH:MM:SS.nnnnnnnnn (19)
HOURS_WIDTH = {"minutes": 6, "seconds": 9, "nanoseconds": 19}
HEADER = "TIMESHEET DAILY ACTIVITY REPORT"
UNITS = {"day": "days", "week": "weeks", "month": "months", "year": "years"}
DAY_MARKER = "\U0001f4c5"  # calendar emoji, as in the shell tool's output


Keep = Callable[[str, str], bool]  # (project, task) -> shown: counted in Tracked and the rows


@dataclass
class _Group:
    project: str | None
    seconds: float = 0.0
    keys: set[object] = field(default_factory=set)  # distinct tasks (or entries) in the group


@dataclass(frozen=True)
class TimesheetTask:
    project: str
    title: str
    seconds: float
    count: int


@dataclass(frozen=True)
class MachineSlot:
    """One piece of a timeslot as the timesheet sees it: its span, AFK state and task.

    ``has_events``: the piece carries at least one event of a selected source. ``afk``: an AFK
    status event falls in the piece (the machine was away). ``inactive``: the piece is untracked
    (no event) or has an AFK event; the timeclock file can take it over.
    ``project``, ``title`` and ``task_key`` name the task the piece belongs to; ``task_key``
    identifies it (None: no task). A ``tagged`` piece is time labelled by the timeclock file: it
    has no events of its own, counts as a task (Tracked, not AFK), and its names are the entry's.
    """

    start: datetime
    end: datetime
    has_events: bool
    has_afk_state: bool  # the afk source covers this piece
    afk: bool = False
    inactive: bool = False
    project: str | None = None
    title: str | None = None
    task_key: object = None
    tagged: bool = False


@dataclass(frozen=True)
class TimesheetPeriod:
    label: str
    check_in: datetime  # exact start of the first machine span in the period
    check_out: datetime  # exact end of the last machine span in the period
    active_seconds: float | None  # None when the afk source is not selected
    tracked_seconds: float
    untracked_seconds: float
    wall_seconds: float
    tasks: tuple[TimesheetTask, ...]
    inactive_seconds: float


def clock(seconds: float, precision: Precision = "minutes") -> str:
    """A duration as HH:MM, HH:MM:SS or HH:MM:SS.nnnnnnnnn, rounded (halves up) to the unit."""
    if precision == "nanoseconds":
        total = round(seconds * 1_000_000_000)
        hours, rest = divmod(total, 3600 * 1_000_000_000)
        minutes, rest = divmod(rest, 60 * 1_000_000_000)
        secs, nanos = divmod(rest, 1_000_000_000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{nanos:09d}"
    if precision == "seconds":
        total = math.floor(seconds + 0.5)
        hours, rest = divmod(total, 3600)
        minutes, secs = divmod(rest, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    minutes = math.floor(seconds / 60 + 0.5)
    hours, rest = divmod(minutes, 60)
    return f"{hours:02d}:{rest:02d}"


def bucket_key(moment: datetime, mode: Mode, day_start_hour: int) -> date:
    """Start date of the bucket holding ``moment``, which must already be in the report zone.

    The logical day starts at ``day_start_hour``. Weeks start on Monday, months on the 1st.
    """
    logical = (moment - timedelta(hours=day_start_hour)).date()
    if mode == "day":
        return logical
    if mode == "week":
        return logical - timedelta(days=logical.weekday())
    if mode == "month":
        return logical.replace(day=1)
    return logical.replace(month=1, day=1)


def bucket_starts(start: datetime, end: datetime, mode: Mode, day_start_hour: int) -> list[date]:
    """Every bucket start from the one holding ``start`` to the one holding ``end``."""
    current = bucket_key(start, mode, day_start_hour)
    last = bucket_key(end, mode, day_start_hour)
    starts = []
    while current <= last:
        starts.append(current)
        current = next_bucket_start(current, mode)
    return starts


def _label(key: date, mode: Mode) -> str:
    first = key.strftime("%A, %b %d, %Y")
    if mode == "day":
        return first
    last = next_bucket_start(key, mode) - timedelta(days=1)
    return f"{first} - {last.strftime('%A, %b %d, %Y')}"


@dataclass(frozen=True)
class Counters:
    """Totals of a span, summed over its periods (seconds). ``active`` is None without AFK data.

    The counter rules are those of the timesheet (see the module docstring): Tracked + Untracked
    and Active + Inactive each equal the wall clock when the afk source is read.
    """

    wall: float
    tracked: float
    untracked: float
    inactive: float
    active: float | None

    @property
    def afk_events(self) -> float | None:
        """AFK-event time inside Tracked (Tracked minus Active); None without AFK data."""
        return None if self.active is None else self.tracked - self.active


def counters(periods: Iterable[TimesheetPeriod]) -> Counters:
    """The totals of the given periods (see Counters)."""
    periods = list(periods)
    active = [p.active_seconds for p in periods]
    return Counters(
        wall=sum(p.wall_seconds for p in periods),
        tracked=sum(p.tracked_seconds for p in periods),
        untracked=sum(p.untracked_seconds for p in periods),
        inactive=sum(p.inactive_seconds for p in periods),
        active=None if any(a is None for a in active) else sum(a or 0.0 for a in active),
    )


def span_counters(
    machine: Iterable[MachineSlot],
    start: datetime,
    end: datetime,
    day_start_hour: int,
    tz: tzinfo,
    mode: Mode = "day",
    keep: Keep | None = None,
) -> Counters:
    """The totals of the machine pieces between start and end, period by period (see Counters)."""
    return counters(build_timesheet([], mode, start, end, day_start_hour, tz, list(machine), keep))


def _shown(keep: Keep | None, piece: MachineSlot) -> bool:
    """AFK-only time always shows; a task, or a tagged entry, shows when the filter keeps it."""
    if piece.task_key is None or keep is None:
        return True
    return keep(piece.project or NO_PROJECT, piece.title or NO_TASK)


def _summarise(
    machine: list[MachineSlot],
    lo: datetime,
    hi: datetime,
    key: date,
    mode: Mode,
    keep: Keep | None,
) -> TimesheetPeriod | None:
    """One period's summary from the machine pieces clipped to [lo, hi); None when none remain.

    Tracked is the time of the shown pieces that carry an event (a tagged entry counts as one).
    Active is the tracked time without an AFK event (needs the afk source; None without it).
    Inactive is the untracked time (no event) plus the AFK-event time; without the afk source it
    is the untracked time alone. Untracked is the wall clock left after Tracked.
    The filter (``keep``) decides what is shown: the rows, Tracked and Active. Inactive does not
    depend on the filter, except that a filtered-out tagged entry stays Inactive.
    """
    known = False  # the afk source covers the pieces
    events = afk = tagged_hidden = tracked = active = 0.0
    clipped: list[tuple[datetime, datetime]] = []
    groups: dict[str | None, _Group] = {}
    for piece in machine:
        begin, finish = max(piece.start, lo), min(piece.end, hi)
        if finish <= begin:
            continue
        clipped.append((begin, finish))
        seconds = (finish - begin).total_seconds()
        known = known or piece.has_afk_state
        has_event = piece.tagged or piece.has_events
        shown = _shown(keep, piece)
        if has_event:
            events += seconds
        if piece.afk:
            afk += seconds
        if piece.tagged and not shown:
            tagged_hidden += seconds
        if shown and has_event:
            tracked += seconds
            if not piece.afk:
                active += seconds
        if piece.task_key is not None and shown:
            group = groups.setdefault(piece.title, _Group(project=piece.project))
            group.seconds += seconds
            group.keys.add(piece.task_key)

    if not clipped:
        return None
    tasks = []
    for title in sorted(groups, key=lambda t: (t is not None, t or "")):
        group = groups[title]
        tasks.append(
            TimesheetTask(
                project=_text(group.project, NO_PROJECT),
                title=_text(title, NO_TASK),
                seconds=group.seconds,
                count=len(group.keys),
            )
        )
    check_in = min(begin for begin, _ in clipped)
    check_out = max(end for _, end in clipped)
    wall = (check_out - check_in).total_seconds()
    return TimesheetPeriod(
        label=_label(key, mode),
        check_in=check_in,
        check_out=check_out,
        active_seconds=active if known else None,
        tracked_seconds=tracked,
        inactive_seconds=max(wall - events, 0.0) + afk + tagged_hidden,
        untracked_seconds=max(wall - tracked, 0.0),
        wall_seconds=wall,
        tasks=tuple(tasks),
    )


def _text(value: object, fallback: str) -> str:
    return str(value) if value else fallback


def machine_slots_from_timeslots(slots: Iterable[ReportTimelineSlot]) -> list[MachineSlot]:
    """Timeslots as machine pieces: the AFK state, and the primary task with its identity."""
    pieces = []
    for slot in slots:
        task = slot.task_event
        afk = slot.afk_state == "afk"
        has_events = bool(slot.events)
        pieces.append(
            MachineSlot(
                start=slot.start,
                end=slot.end,
                has_events=has_events,
                has_afk_state=slot.afk_state is not None,
                afk=afk,
                inactive=afk or not has_events,
                project=None if task is None else _text(task.data.get("project"), NO_PROJECT),
                title=None if task is None else _text(task.data.get("title"), NO_TASK),
                task_key=None if task is None else (task.uuid or id(task)),
            )
        )
    return pieces


def machine_slots_from_events(events: Iterable[Event]) -> list[MachineSlot]:
    """Task events as machine pieces: the tasks-only view (no AFK state, every piece has events)."""
    return [
        MachineSlot(
            start=event.timestamp,
            end=event.timestamp + event.duration,
            has_events=True,
            has_afk_state=False,
            project=_text(event.data.get("project"), NO_PROJECT),
            title=_text(event.data.get("title"), NO_TASK),
            task_key=id(event),
        )
        for event in events
    ]


def build_timesheet(
    events: Iterable[Event],
    mode: Mode,
    start: datetime,
    end: datetime,
    day_start_hour: int,
    tz: tzinfo,
    machine: Iterable[MachineSlot] | None = None,
    keep: Keep | None = None,
) -> list[TimesheetPeriod]:
    """Summaries of every period between ``start`` and ``end``, empty periods omitted.

    ``machine`` are the timeslot pieces (see machine_slots_from_timeslots and apply_timeclock).
    When omitted, the task events stand in for them: the tasks-only report. ``keep`` decides which
    tasks and tagged entries are shown (see _summarise).
    """
    spans = list(machine) if machine is not None else machine_slots_from_events(events)
    periods = []
    for key in bucket_starts(start.astimezone(tz), end.astimezone(tz), mode, day_start_hour):
        lo = day_boundary(key, day_start_hour, tz)
        hi = day_boundary(next_bucket_start(key, mode), day_start_hour, tz)
        period = _summarise(spans, lo, hi, key, mode, keep)
        if period is not None:
            periods.append(period)
    return periods


def _clock(moment: datetime, tz: tzinfo, precision: Precision = "minutes") -> str:
    """A clock time in the report zone, 24-hour: 09:00, 09:00:12, or 09:00:12.000000000.

    Event timestamps have microsecond precision, so the nanosecond digits end in 000.
    """
    local = moment.astimezone(tz)
    if precision == "nanoseconds":
        return f"{local:%H:%M:%S}.{local.microsecond * 1000:09d}"
    if precision == "seconds":
        return local.strftime("%H:%M:%S")
    return local.strftime("%H:%M")


def layout(columns: int | None) -> int:
    """The report width: the whole terminal, or DEFAULT_WIDTH when there is no terminal."""
    return DEFAULT_WIDTH if columns is None else columns


def _pack(tokens: list[str], width: int, indent: str, joiner: str) -> list[str]:
    """Join ``tokens`` with ``joiner`` into lines of at most ``width`` columns.

    A token that does not fit on a line starts the next one. A token longer than a whole line is
    cut, so no text is lost: the continuation lines begin with ``indent``. Widths are display
    columns, so wide characters are counted correctly.
    """
    lines: list[str] = []
    current = ""
    pending = list(tokens)
    while pending:
        token = pending.pop(0)
        budget = width if not lines else width - display_width(indent)
        trial = f"{current}{joiner}{token}" if current else token
        if display_width(trial) <= budget:
            current = trial
        elif current:
            lines.append(current)
            current = ""
            pending.insert(0, token)
        else:
            head = _take(token, budget)
            lines.append(head)
            pending.insert(0, token[len(head) :])  # an empty rest is a no-op
    if current:
        lines.append(current)
    if not lines:
        return [""]
    return [lines[0]] + [indent + line for line in lines[1:]]


def table_columns(width: int, precision: Precision, longest_project: int) -> tuple[int, int]:
    """Project and title column widths; with the fixed columns they add up to ``width``.

    The project column is as wide as its longest name when there is room (at most 45% of the
    free space); the title takes the rest, at least MIN_TITLE columns.
    """
    free = width - (18 + HOURS_WIDTH[precision])  # 4 indent, 3 separators, Count 5
    project = max(MIN_PROJECT, min(max(longest_project, MIN_PROJECT), round(0.45 * free)))
    # Below the supported minimum (see the README) the columns shrink to 1 and lines overflow
    project = max(1, min(project, free - MIN_TITLE))
    return project, max(1, free - project)


def _take(text: str, width: int, from_end: bool = False) -> str:
    """The longest start (or end) of ``text`` that fits ``width`` display columns."""
    chars = list(reversed(text)) if from_end else list(text)
    # Widths only grow along the prefix, so the characters that fit are a prefix of ``chars``
    fits = sum(1 for used in accumulate(display_width(c) for c in chars) if used <= width)
    kept = chars[:fits]
    return "".join(reversed(kept)) if from_end else "".join(kept)


def _amount(seconds: float | None, precision: Precision = "minutes") -> str:
    """The clock value, or "--" when the value is unknown (the afk source is not selected)."""
    return "--" if seconds is None else clock(seconds, precision)


def _aligned(rows: list[list[str]], width: int) -> list[str]:
    """Rows of "Label: value" parts, with the values of each column lined up on their left edge.

    Each column has one label width (its widest label, its colon and one space) and one value
    width, so the values of a column start at the same place and the separators line up. If the
    aligned rows would not fit ``width``, each row is wrapped on its own instead.
    """
    pairs = [[tuple(part.split(": ", 1)) for part in row] for row in rows]
    columns = max(len(row) for row in pairs)
    label_widths = [
        max(len(label) for row in pairs if i < len(row) for label, _ in [row[i]]) + 2
        for i in range(columns)
    ]
    value_widths = [
        max(len(value) for row in pairs if i < len(row) for _, value in [row[i]])
        for i in range(columns)
    ]
    lines = []
    for row in pairs:
        cells = [
            f"{label}:".ljust(label_widths[i]) + value.ljust(value_widths[i])
            for i, (label, value) in enumerate(row)
        ]
        lines.append("   " + " | ".join(cells).rstrip())
    if any(display_width(line) > width for line in lines):
        return [line for row in rows for line in _flow(row, width)]
    return lines


def _period_lines(
    period: TimesheetPeriod, tz: tzinfo, precision: Precision, width: int
) -> list[str]:
    """A period's times: Check-in, Check-out, Wall Clock; then Tracked, Active; then Untracked,
    Inactive."""
    first = [
        f"Check-in: {_clock(period.check_in, tz, precision)}",
        f"Check-out: {_clock(period.check_out, tz, precision)}",
        f"Wall Clock: {clock(period.wall_seconds, precision)}",
    ]
    second = [
        f"Tracked: {clock(period.tracked_seconds, precision)}",
        f"Active: {_amount(period.active_seconds, precision)}",
    ]
    third = [
        f"Untracked: {clock(period.untracked_seconds, precision)}",
        f"Inactive: {clock(period.inactive_seconds, precision)}",
    ]
    return _aligned([first, second, third], width)


def _flow(parts: list[str], width: int) -> list[str]:
    """Labelled values on lines of ``width`` columns, joined by " | ", wrapped with indentation."""
    lines = _pack(parts, width - 3, " " * 5, " | ")
    return ["   " + lines[0], *lines[1:]]


def _total_parts(periods: list[TimesheetPeriod], precision: Precision) -> list[str]:
    def total(values: list[float | None]) -> float | None:
        if not values or any(v is None for v in values):
            return None
        return sum(v for v in values if v is not None)

    active = total([p.active_seconds for p in periods])
    inactive = sum(p.inactive_seconds for p in periods)
    tracked = sum(p.tracked_seconds for p in periods)
    untracked = sum(p.untracked_seconds for p in periods)
    wall = sum(p.wall_seconds for p in periods)
    parts = [
        f"Tracked: {clock(tracked, precision)}",
        f"Untracked: {clock(untracked, precision)}",
        f"Inactive: {clock(inactive, precision)}",
    ]
    parts += [f"Active: {_amount(active, precision)}", f"Wall Clock: {clock(wall, precision)}"]
    return parts


def _task_rows(
    task: TimesheetTask, project_width: int, title_width: int, precision: Precision
) -> list[str]:
    """One task as one or more lines: the first carries the hours and count, the rest continue."""
    hours_width = HOURS_WIDTH[precision]
    projects = _pack(_dotted(task.project), project_width, CONTINUATION, "")
    titles = _pack(task.title.split(" "), title_width, CONTINUATION, " ")
    rows = []
    for index in range(max(len(projects), len(titles))):
        project = projects[index] if index < len(projects) else ""
        title = titles[index] if index < len(titles) else ""
        if index == 0:
            hours = f"{clock(task.seconds, precision):>{hours_width}}"
            count = f"{task.count:>5}"
        else:
            hours, count = " " * hours_width, " " * 5
        rows.append(
            f"    {ljust_display(project, project_width)} | "
            f"{ljust_display(title, title_width)} | {hours} | {count}"
        )
    return rows


def _dotted(project: str) -> list[str]:
    """Project levels as tokens that keep their dots (so wrapping happens at a dot)."""
    levels = project.split(".")
    return [f"{level}." for level in levels[:-1]] + [levels[-1]]


def format_timesheet(
    periods: list[TimesheetPeriod],
    mode: Mode,
    tz: tzinfo,
    width: int = DEFAULT_WIDTH,
    precision: Precision = "minutes",
) -> list[str]:
    """The report as lines, at most ``width`` columns wide: names and times wrap, never cut."""
    longest = max((len(t.project) for p in periods for t in p.tasks), default=0)
    project_width, title_width = table_columns(width - TABLE_MARGIN, precision, longest)
    hours_width = HOURS_WIDTH[precision]
    rule = "=" * width
    lines = [rule, f"{HEADER:^{width}}", rule]
    for period in periods:
        lines.append("")
        lines.append(f"{DAY_MARKER} {period.label}")
        lines.extend(_period_lines(period, tz, precision, width))
        lines.append("-" * width)
        lines.append(
            f"    {'Project':<{project_width}} | {'Task Title':<{title_width}} | "
            f"{'Hours':<{hours_width}} | Count"
        )
        lines.append(
            f"    {'-' * project_width} | {'-' * title_width} | {'-' * hours_width} | {'-' * 5}"
        )
        for task in period.tasks:
            lines.extend(_task_rows(task, project_width, title_width, precision))
    lines.append("")
    lines.append(rule)
    lines.append(" GRAND TOTALS")
    lines.extend(_flow(_total_parts(periods, precision), width))
    lines.append(f" Across {len(periods)} active {UNITS[mode]}")
    lines.append(rule)
    return lines


def print_timesheet_report(
    events: Iterable[Event],
    mode: Mode,
    start: datetime,
    end: datetime,
    day_start_hour: int,
    tz: tzinfo,
    machine: Iterable[MachineSlot] | None = None,
    columns: int | None = None,
    precision: Precision = "minutes",
    keep: Keep | None = None,
) -> None:
    """Print the report for a terminal of ``columns`` (None: not a terminal, 78 wide)."""
    periods = build_timesheet(events, mode, start, end, day_start_hour, tz, machine, keep)
    for line in format_timesheet(periods, mode, tz, layout(columns), precision):
        print(line)
