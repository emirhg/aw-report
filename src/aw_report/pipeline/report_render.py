"""
Hierarchical report rendering (print to stdout).

Renders task-based or category-based hierarchical reports with productivity
metrics, detail levels, and sorting options. Used by the --timesheet output mode.
"""

import warnings
from datetime import datetime, timedelta
from typing import Any

from aw_report.core.filtering import NO_PROJECT
from aw_report.pipeline.models import ReportTotals
from aw_report.pipeline.processors import ProductivityBreakdown
from aw_report.pipeline.timesheet_render import Counters
from aw_report.utils.deprecation import deprecated
from aw_report.utils.formatting import (
    format_duration,
    format_duration_tracked_prod,
    get_terminal_width,
    sanitize_title,
    to_local_time,
    truncate_title,
)


def print_report_summary(
    title: str,
    period: str,
    start_time: datetime,
    end_time: datetime,
    total_duration: timedelta,
    task_based: bool,
    non_afk_time: timedelta | None = None,
    productive_time: timedelta | None = None,
    productive_task_time: timedelta | None = None,
    first_event_time: datetime | None = None,
    last_event_time: datetime | None = None,
    tracked_activity: timedelta | None = None,
    distracting_time: timedelta | None = None,
    unscored_time: timedelta | None = None,
    total_score: float | None = None,
    current_session_start: datetime | None = None,
    current_session_end: datetime | None = None,
    current_session_duration: timedelta | None = None,
    last_break_start: datetime | None = None,
    last_break_end: datetime | None = None,
    last_break_duration: timedelta | None = None,
    total_offline_time: timedelta | None = None,
    afk_time: timedelta | None = None,
    total_time_all: timedelta | None = None,
    wall_clock: timedelta | None = None,
) -> None:
    """Print report header with SUMMARY section at the top.

    Displays period info and metrics in a clean aligned format at the top.

    Metric Semantics:
    - Active Time (non_afk_time): Keyboard/mouse focus time (non-AFK events only)
    - AFK Time: Away-from-keyboard idle periods (subset of Online Time)
    - Online Time: Total system recording time (Active + AFK combined) = non_afk_time + afk_time
    - Offline Time: System powered off during task work
    - Total Time: Online + Offline = full wall-clock duration
    - Project Tracking %: tracked_time / total_time × 100

    Note: AFK time is NOT shown in this SUMMARY section (it appears in TOTALS to avoid duplication).

    Args:
        title: Report title (centered with = padding)
        period: Period descriptor (e.g., ":today", ":yesterday")
        start_time: Start of report period
        end_time: End of report period
        total_duration: Total project-tracked time
        task_based: If True, show task-based metrics; if False, show category-based
        non_afk_time: Total Active Time (non-AFK only; focused work periods, must be present for
        metric display)
        productive_time: Total productive time
        productive_task_time: Productive time on tracked projects (task-based only)
        first_event_time: Time of first activity
        last_event_time: Time of last activity
        distracting_time: Time spent on distracting activities
        unscored_time: Time with no productivity score
        total_score: Overall productivity score
        current_session_start: Start of current work session
        current_session_end: End of current work session
        current_session_duration: Duration of current session
        last_break_start: Start of last break
        last_break_end: End of last break
        last_break_duration: Duration of last break
        total_offline_time: Total time system was offline (from OFFLINE-tagged tasks)
    """
    if not task_based:
        warnings.warn(
            "Category-based layout (task_based=False) is deprecated and will be removed; "
            "the report pipeline always uses the project > task layout.",
            DeprecationWarning,
            stacklevel=2,
        )
    width = get_terminal_width()

    print(title.center(width, "="))

    # SUMMARY section: period, online tracking time, and metrics (NO AFK time)
    print("SUMMARY")
    print("─" * width)

    # Build period line with elapsed window if available
    period_line = f"Period{' ' * (32 - 6)}{period}"
    if first_event_time and last_event_time:
        first_str = to_local_time(first_event_time).strftime("%H:%M:%S")
        last_str = to_local_time(last_event_time).strftime("%H:%M:%S")
        # BUG(period-header-date): the dates come from the UTC datetimes, but the times are local.
        # In the evening (UTC-6, after about 18:00) the end date shows the next day, e.g.
        # "to 2026-12-08 22:07:03" on 2026-12-07. Fix: use to_local_time(...).date(). Not fixed yet.
        first_date = first_event_time.date()
        last_date = last_event_time.date()
        window_str = f"({first_date} {first_str} to {last_date} {last_str})"
        period_line += f" {window_str}"
    print(period_line)

    if wall_clock is not None:
        from aw_report.utils.formatting import format_duration

        print(f"Wall Clock{' ' * (32 - 10)}{format_duration(wall_clock)}")
    # Show actual tracked activity window (first to last event) with duration if available
    # Use passed tracked_activity if provided, otherwise calculate from event times
    elif tracked_activity or (first_event_time and last_event_time):
        from aw_report.utils.formatting import format_duration

        if tracked_activity:
            tracked_duration = tracked_activity
        else:
            assert first_event_time is not None and last_event_time is not None
            tracked_duration = last_event_time - first_event_time

        duration_str = format_duration(tracked_duration)
        print(f"Tracked Activity{' ' * (32 - 16)}{duration_str}")

    if non_afk_time and first_event_time and last_event_time:
        # Calculate total tracking time for percentage denominator
        # Prefer total_time_all (online time: AFK + non-AFK combined) for accurate percentages
        # Fallback to non_afk_time + offline_time if total_time_all unavailable
        if total_time_all and total_time_all > timedelta(0):
            total_tracking_time = total_time_all
        else:
            # Fallback: sum individual time components (Active + AFK + Offline)
            afk_duration = afk_time if afk_time else timedelta(0)
            total_offline_duration = total_offline_time if total_offline_time else timedelta(0)
            total_tracking_time = non_afk_time + afk_duration + total_offline_duration

        # Display online time only (clarify it's not total)
        online_time_str = format_duration(non_afk_time)

        summary_line = f"Active Time{' ' * (32 - 11)}{online_time_str}"
        print(summary_line)

        if task_based:
            # Calculate percentage against total tracking time (online + offline)
            task_time_pct = (
                (total_duration.total_seconds() / total_tracking_time.total_seconds() * 100)
                if total_tracking_time.total_seconds() > 0
                else 0
            )
            proj_track_str = f"{task_time_pct:.1f}% ({format_duration(total_duration)})"
            print(f"Project Tracking{' ' * (32 - 16)}{proj_track_str}")

            task_productive_pct: float = 0
            if productive_task_time and total_duration.total_seconds() > 0:
                task_productive_pct = (
                    productive_task_time.total_seconds() / total_duration.total_seconds() * 100
                )
            if task_time_pct > 0 and productive_task_time:
                focus_str = f"{task_productive_pct:.1f}% ({format_duration(productive_task_time)})"
                print(f"Focus time{' ' * (32 - 10)}{focus_str}")

            if productive_time and productive_task_time:
                untracked_productive_time = productive_time - productive_task_time
                untracked_productive_pct = (
                    (untracked_productive_time / total_tracking_time * 100)
                    if total_tracking_time
                    else 0
                )
                untracked_str = (
                    f"{untracked_productive_pct:.1f}% "
                    f"({format_duration(untracked_productive_time)})"
                )
                print(f"Untracked productivity{' ' * (32 - 21)}{untracked_str}")

        # Calculate productivity percentage of total time
        total_productive_pct: float = 0
        if productive_time and total_tracking_time.total_seconds() > 0:
            total_productive_pct = (
                productive_time.total_seconds() / total_tracking_time.total_seconds() * 100
            )

        if productive_time:
            overall_prod_str = f"{total_productive_pct:.1f}% ({format_duration(productive_time)})"
            print(f"Overall productivity{' ' * (32 - 19)}{overall_prod_str}")

        # Print distracting and unscored time (common to both modes)
        if distracting_time:
            # total_tracking_time is positive here: this block is gated on non_afk_time above.
            distracting_pct = distracting_time / total_tracking_time * 100
            distracting_str = f"{distracting_pct:.1f}% ({format_duration(distracting_time)})"
            print(f"Overall distracting time{' ' * (32 - 23)}{distracting_str}")

        if unscored_time:
            unscored_pct = unscored_time / total_tracking_time * 100
            unscored_str = f"{unscored_pct:.1f}% ({format_duration(unscored_time)})"
            print(f"Unscored time{' ' * (32 - 12)}{unscored_str}")

        # Print current session and last break information
        if current_session_duration and current_session_start and current_session_end:
            session_start_str = to_local_time(current_session_start).strftime("%H:%M")
            session_end_str = to_local_time(current_session_end).strftime("%H:%M")
            session_str = (
                f"{format_duration(current_session_duration)} "
                f"({session_start_str} to {session_end_str})"
            )
            print(f"Current Session{' ' * (32 - len('Current Session'))}{session_str}")

        # Only show Last Break if it's not due to offline time
        if last_break_duration and last_break_start and last_break_end:
            # Check if the break gap is primarily due to offline time
            break_is_offline_gap = (
                total_offline_time
                and last_break_duration > timedelta(hours=1)
                and total_offline_time > timedelta(0)
            )
            if not break_is_offline_gap:
                break_start_str = to_local_time(last_break_start).strftime("%H:%M")
                break_end_str = to_local_time(last_break_end).strftime("%H:%M")
                break_str = (
                    f"{format_duration(last_break_duration)} ({break_start_str} to {break_end_str})"
                )
                print(f"Last Break{' ' * (32 - 10)}{break_str}")

    print("-" * width)


TOTALS_LABEL_WIDTH = 48
TOTALS_INDENT_STEP = 2


def print_totals_line(level: int, label: str, value_str: str) -> None:
    """Print one TOTALS line. Level 0 is the root; each deeper level indents by TOTALS_INDENT_STEP.

    The value is indented to the same column as its label, so the pair shifts as a unit.
    """
    indent = " " * (level * TOTALS_INDENT_STEP)
    print(f"{(indent + label).ljust(TOTALS_LABEL_WIDTH)}{indent}{value_str}")


def print_totals_table(counters: Counters, productivity: ProductivityBreakdown | None) -> None:
    """The TOTALS table: rows are the parts of the wall clock, columns are the dimensions of time.

    Wall Clock is Active plus Inactive, and Inactive is AFK events plus Untracked. Tracked is
    Active plus AFK events. Productive and Unproductive split the tracked rows by window category,
    and Undefined is what is left of a tracked row, so Productive + Unproductive + Undefined equals
    Tracked on every tracked row. Without the afk source Active and AFK events show "--", and
    Inactive is the untracked time. Without productivity (the default; ``--productivity`` turns it
    on) the three split columns are left out.
    """
    label_width = 14
    value_width = 13
    split = productivity is not None
    headers = ["Wall Clock", "Tracked"] + (
        ["Productive", "Unproductive", "Undefined"] if split else []
    )

    def cell(value: float | None) -> str:
        return "--" if value is None else format_duration(timedelta(seconds=value))

    def row(label: str, cells: list[float | None]) -> None:
        cells = cells + [None] * (len(headers) - len(cells))
        print(f"{label:<{label_width}}" + "".join(f"{cell(v):>{value_width}}" for v in cells))

    def tracked_split(tracked: float | None, prod: float, unprod: float) -> list[float | None]:
        if tracked is None:
            return [None, None, None]
        return [prod, unprod, max(tracked - prod - unprod, 0.0)]

    active = counters.active
    afk = counters.afk_events
    if productivity is not None:
        active_prod = productivity.active_productive.total_seconds()
        active_unprod = productivity.active_unproductive.total_seconds()
        afk_prod = productivity.afk_productive.total_seconds()
        afk_unprod = productivity.afk_unproductive.total_seconds()
    else:
        active_prod = active_unprod = afk_prod = afk_unprod = 0.0

    print(f"{'':<{label_width}}" + "".join(f"{h:>{value_width}}" for h in headers))
    row(
        "Active",
        [active, active] + (tracked_split(active, active_prod, active_unprod) if split else []),
    )
    row("Inactive", [counters.inactive])
    row("  AFK events", [afk, afk] + (tracked_split(afk, afk_prod, afk_unprod) if split else []))
    row("  Untracked", [counters.untracked])
    total: list[float | None] = [counters.wall, counters.tracked]
    if split:
        known = active is not None
        total += [
            active_prod + afk_prod if known else None,
            active_unprod + afk_unprod if known else None,
            counters.tracked - (active_prod + active_unprod + afk_prod + afk_unprod)
            if known
            else None,
        ]
    row("Total", total)


def print_report_totals(
    total_time_all: timedelta | ReportTotals,
    total_productive_all: timedelta | None = None,
    total_afk: timedelta | None = None,
    total_offline: timedelta | None = None,
    total_non_afk: timedelta | None = None,
    total_break: timedelta | None = None,
    tracked_activity: timedelta | None = None,
    first_event_time: datetime | None = None,
    last_event_time: datetime | None = None,
    productivity: ProductivityBreakdown | None = None,
    counters: Counters | None = None,
) -> None:
    """Print TOTALS section with hierarchical breakdown of time composition.

    With ``counters`` (the timesheet's counter rules, see Counters) the section is the table of
    print_totals_table; the other arguments then only add the offline and break lines.

    Shows Total Time (grand total of all system-recorded time) with nested breakdown:
    - Online Time (AFK + non-AFK combined; time system was actively recording)
      - Active Time (non-AFK only; focused work periods)
      - AFK time (idle periods; system still recording)
    - Time Worked While System Offline (work done when system powered off)

    Supports both old-style raw parameters and new ReportTotals object:

    Old way (deprecated but still works):
        print_report_totals(
            total_time_all=timedelta(hours=17),
            total_productive_all=timedelta(hours=8),
            total_afk=timedelta(hours=1),
            total_offline=timedelta(hours=2),
            total_non_afk=timedelta(hours=15)
        )

    New way (recommended):
        totals = ReportTotals(
            online_time=timedelta(hours=17),
            productive_time=timedelta(hours=8),
            afk_time=timedelta(hours=1),
            offline_time=timedelta(hours=2)
        )
        print_report_totals(totals)

    Args:
        total_time_all: Either a ReportTotals object (new) or Online Time timedelta (old,
        deprecated)
        total_productive_all: (Old API) Grand total productive time
        total_afk: (Old API) Total AFK time (for nested breakdown, shown only if non-zero)
        total_offline: (Old API) Time Worked While System Offline (shown only if non-zero)
        total_non_afk: (Old API) Active Time — non-AFK time only (for nested breakdown, shown only
        if non-zero)
    """
    if counters is not None:
        print()
        print("TOTALS")
        print("─" * get_terminal_width())
        print_totals_table(counters, productivity)
        if total_offline and total_offline > timedelta(seconds=1):
            print_totals_line(0, "Offline", format_duration(total_offline))
        if total_break and total_break > timedelta(0):
            print_totals_line(0, "Break Time", format_duration(total_break))
        print("=" * get_terminal_width())
        return

    # Handle both old-style parameters and new ReportTotals object
    if isinstance(total_time_all, ReportTotals):
        # New API: accept ReportTotals object
        totals = total_time_all
        online_time = totals.online_time or timedelta(0)
        productive_time = totals.productive_time or timedelta(0)
        afk_time = totals.afk_time
        offline_time = totals.offline_time
        active_time = totals.active_time
    else:
        # Old API: accept raw timedelta parameters
        online_time = total_time_all or timedelta(0)
        productive_time = total_productive_all or timedelta(0)
        afk_time = total_afk
        offline_time = total_offline
        active_time = total_non_afk

    width = get_terminal_width()

    print()
    print("TOTALS")
    print("─" * width)

    # Total Time = Worked Time + Break Time (the two components already shown below).
    # NOTE: Do NOT use `last_event_time - first_event_time` here — that raw event-window
    # span includes idle time between logical days (which break_time correctly excludes,
    # per the per-day break calculation in core/report_slot.py), so it overcounts for any
    # multi-day period and can be wildly wrong for sparse/filtered queries over long spans
    # (e.g. --project X :all spanning months of mostly-idle calendar time).
    worked_time = online_time + (offline_time if offline_time else timedelta(0))
    break_time = total_break if total_break else timedelta(0)
    tracked_activity = worked_time + break_time

    # Top-down tree: each child is one level deeper than its parent
    print_totals_line(
        0, "Total Time", format_duration_tracked_prod(tracked_activity, productive_time)
    )
    print_totals_line(1, "Worked Time", format_duration_tracked_prod(worked_time, productive_time))
    print_totals_line(2, "Online", format_duration_tracked_prod(online_time, productive_time))

    if active_time and active_time > timedelta(0):
        print_totals_line(3, "Active Time", format_duration(active_time))
        if productivity is not None:
            print_totals_line(4, "Productive", format_duration(productivity.active_productive))
            print_totals_line(4, "Unproductive", format_duration(productivity.active_unproductive))
            print_totals_line(4, "Undefined", format_duration(productivity.active_undefined))

    if afk_time and afk_time > timedelta(0):
        print_totals_line(3, "AFK time", format_duration(afk_time))
        if productivity is not None:
            print_totals_line(4, "Productive", format_duration(productivity.afk_productive))
            print_totals_line(4, "Unproductive", format_duration(productivity.afk_unproductive))
            print_totals_line(4, "Undefined", format_duration(productivity.afk_undefined))

    # Offline: only if present and significant (> 1 second)
    if offline_time and offline_time > timedelta(seconds=1):
        print_totals_line(2, "Offline", format_duration(offline_time))

    # Break time (gaps between work sessions) - only if present
    if total_break and total_break > timedelta(0):
        print_totals_line(1, "Break Time", format_duration(total_break))

    print("=" * width)


@deprecated("Not used by the report pipeline.")
def print_summary_total(
    total_duration: timedelta,
    productive_duration: timedelta | None = None,
    total_score: float | None = None,
) -> None:
    """Print summary total line with duration and productivity.

    Used by both hierarchical and timeline reports for consistent output format.
    Displays: Total Time: HH:MM:SS  [prod XX%]
    Right-aligned to terminal width for visual consistency.

    Args:
        total_duration: Total duration to display
        productive_duration: Optional productive time within total (for % calculation)
        total_score: Optional total productivity score (not used in output, for compatibility)
    """
    width = get_terminal_width()
    prod_or_zero = productive_duration or timedelta(0)
    summary_line = f"Total Time: {format_duration_tracked_prod(total_duration, prod_or_zero)}"
    print(summary_line.rjust(width))


@deprecated("Not used by the report pipeline; print_report_summary() is used instead.")
def print_report_header(
    title: str,
    period: str,
    start_time: datetime,
    end_time: datetime,
    total_duration: timedelta,
    task_based: bool,
    non_afk_time: timedelta | None = None,
    productive_time: timedelta | None = None,
    productive_task_time: timedelta | None = None,
    first_event_time: datetime | None = None,
    last_event_time: datetime | None = None,
    distracting_time: timedelta | None = None,
    unscored_time: timedelta | None = None,
    total_score: float | None = None,
    current_session_start: datetime | None = None,
    current_session_end: datetime | None = None,
    current_session_duration: timedelta | None = None,
    last_break_start: datetime | None = None,
    last_break_end: datetime | None = None,
    last_break_duration: timedelta | None = None,
    total_time_all: timedelta | None = None,
    afk_time: timedelta | None = None,
) -> None:
    """Print shared report header with period, active time, and productivity metrics.

    Used by both hierarchical (print_report) and timeline reports to avoid duplication.
    Handles task-based and non-task-based display modes. Optional parameters allow
    flexible use across different report types.

    Args:
        title: Report title (will be centered and padded with =)
        period: Period descriptor (e.g., ":today", ":yesterday", "2026-07-01 to 2026-07-02")
        start_time: Start of report period
        end_time: End of report period
        total_duration: Total project-tracked time
        task_based: If True, show task-based metrics; if False, show category-based
        non_afk_time: Total non-AFK time (must be present for metric display)
        productive_time: Total productive time
        productive_task_time: Productive time on tracked projects (task-based only)
        first_event_time: Time of first activity (for time window calculation)
        last_event_time: Time of last activity (for time window calculation)
        distracting_time: Time spent on distracting activities
        unscored_time: Time with no productivity score
        total_score: Overall productivity score
        current_session_start: Start of current work session
        current_session_end: End of current work session
        current_session_duration: Duration of current session
        last_break_start: Start of last break
        last_break_end: End of last break
        last_break_duration: Duration of last break
        total_time_all: Total time including untracked (fallback if detailed metrics unavailable)
        afk_time: Time spent away from keyboard
    """
    width = get_terminal_width()

    print(title.center(width, "="))
    # BUG(period-header-date): same as the timeline header above: start_time.date() and
    # end_time.date() are UTC dates, so the local evening shows the next day. Not fixed yet.
    print(f"Period: {period} ({start_time.date()} to {end_time.date()})")

    if non_afk_time and first_event_time and last_event_time:
        # Calculate total active time (non-AFK + AFK)
        total_active_time = non_afk_time + (afk_time if afk_time else timedelta(0))
        active_time_str = format_duration(total_active_time)
        afk_str = format_duration(afk_time) if afk_time else None

        # Format time window from actual non-afk events
        # BUG(period-header-date): same UTC-date problem as the timeline header; see the comment at
        # the first "Period" header in this file. Not fixed yet.
        first_date = first_event_time.date()
        last_date = last_event_time.date()
        first_time_str = to_local_time(first_event_time).strftime("%H:%M")
        last_time_str = to_local_time(last_event_time).strftime("%H:%M")

        time_window = f"{first_date} {first_time_str} to {last_date} {last_time_str}"

        task_time_pct = (
            (total_duration.total_seconds() / non_afk_time.total_seconds() * 100)
            if non_afk_time.total_seconds() > 0
            else 0
        )

        # Calculate productivity percentage of total time
        total_productive_pct: float = 0
        if productive_time and non_afk_time.total_seconds() > 0:
            total_productive_pct = (
                productive_time.total_seconds() / non_afk_time.total_seconds() * 100
            )

        # Calculate productivity percentage of task time
        task_productive_pct: float = 0
        if productive_task_time and total_duration.total_seconds() > 0:
            task_productive_pct = (
                productive_task_time.total_seconds() / total_duration.total_seconds() * 100
            )

        print(f"Active Time: {active_time_str} ({time_window})")
        if afk_str:
            print(f"  • AFK time: {afk_str}")
        if task_based:
            print(f"  • Project Tracking: {task_time_pct:.1f}% ({format_duration(total_duration)})")
            if task_time_pct > 0:
                print(
                    f"  • Focus time: {task_productive_pct:.1f}% "
                    f"({format_duration(productive_task_time or timedelta(0))})"
                )
            if total_score is not None:
                print(f"  • Task Productivity Score: {total_score:.2f}")
            untracked_productive_time = (productive_time or timedelta(0)) - (
                productive_task_time or timedelta(0)
            )
            untracked_productive_pct = (
                (untracked_productive_time / non_afk_time * 100) if non_afk_time else 0
            )
            print(
                f"  • Untracked productivity: {untracked_productive_pct:.1f}% "
                f"({format_duration(untracked_productive_time)})"
            )
            print(
                f"  • Overall productivity: {total_productive_pct:.1f}% "
                f"({format_duration(productive_time or timedelta(0))})"
            )
        else:
            # Non-task-based mode: show tracked projects as 0
            print(f"  • Tracked projects: 0.0% ({format_duration(timedelta(0))})")
            if total_score is not None:
                print(f"  • Overall Productivity Score: {total_score:.2f}")
            untracked_productive_time = (productive_time or timedelta(0)) - (
                productive_task_time or timedelta(0)
            )
            untracked_productive_pct = (
                (untracked_productive_time / non_afk_time * 100) if non_afk_time else 0
            )
            print(
                f"  • Untracked productivity: {untracked_productive_pct:.1f}% "
                f"({format_duration(untracked_productive_time)})"
            )
            print(
                f"  • Overall productivity: {total_productive_pct:.1f}% "
                f"({format_duration(productive_time or timedelta(0))})"
            )

        # Print distracting and unscored time (common to both modes)
        if distracting_time:
            distracting_pct = (distracting_time / non_afk_time * 100) if non_afk_time else 0
            print(
                f"  • Overall distracting time: {distracting_pct:.1f}% "
                f"({format_duration(distracting_time)})"
            )
        if unscored_time:
            unscored_pct = (unscored_time / non_afk_time * 100) if non_afk_time else 0
            print(f"  • Unscored time: {unscored_pct:.1f}% ({format_duration(unscored_time)})")

        # Print current session and last break information
        if current_session_duration and current_session_start and current_session_end:
            session_start_str = to_local_time(current_session_start).strftime("%H:%M")
            session_end_str = to_local_time(current_session_end).strftime("%H:%M")
            print(
                f"Current Session: {format_duration(current_session_duration)} "
                f"({session_start_str} to {session_end_str})"
            )

        if last_break_duration and last_break_start and last_break_end:
            break_start_str = last_break_start.strftime("%H:%M")
            break_end_str = last_break_end.strftime("%H:%M")
            print(
                f"Last Break: {format_duration(last_break_duration)} ({break_start_str} to "
                f"{break_end_str})"
            )

        print("-" * width)
    else:
        # Minimal header when detailed metrics unavailable
        display_total = total_time_all if total_time_all is not None else total_duration
        header = f"Total Time: {format_duration(display_total)}"
        if total_score is not None:
            score_header = f"Productivity Score: {total_score:.2f}"
            print(header.ljust(width - len(score_header)) + score_header)
        else:
            print(header)
        print("-" * width)


def print_report(
    report_data: dict[str, Any],
    period: str,
    start_time: datetime,
    end_time: datetime,
    task_based: bool,
    detail_level: int = 4,
    non_afk_time: timedelta | None = None,
    productive_time: timedelta | None = None,
    productive_task_time: timedelta | None = None,
    first_event_time: datetime | None = None,
    last_event_time: datetime | None = None,
    distracting_time: timedelta | None = None,
    unscored_time: timedelta | None = None,
    productivity: ProductivityBreakdown | None = None,
    counters: Counters | None = None,
    sort_by_duration: bool = False,
    sort_by_score: bool = True,
    current_session_start: datetime | None = None,
    current_session_end: datetime | None = None,
    current_session_duration: timedelta | None = None,
    last_break_start: datetime | None = None,
    last_break_end: datetime | None = None,
    last_break_duration: timedelta | None = None,
    afk_time: timedelta | None = None,
    total_offline_time: timedelta | None = None,
    total_time_all: timedelta | None = None,
    total_break: timedelta | None = None,
) -> None:
    """Print hierarchical report (project-based or category-based).

    Renders a detailed, multi-level report of activities and productivity.
    Task-based mode shows: Project > Task > Category > App > Title hierarchy.
    Category-based mode shows: Category > App > Title hierarchy.

    Args:
        report_data: Hierarchical dict of projects/categories and their breakdown
        period: Period description
        start_time: Period start
        end_time: Period end
        task_based: If True, show task hierarchy; if False, show category hierarchy
        detail_level: Depth of output (1=top-level only, up to 5=window titles)
        non_afk_time: Total non-AFK time for metrics
        productive_time: Total productive time
        productive_task_time: Productive time on tasks (task-based only)
        first_event_time: Time of first activity
        last_event_time: Time of last activity
        distracting_time: Distracting time
        unscored_time: Unscored time
        sort_by_duration: Sort by duration instead of score
        sort_by_score: Sort by productivity score (default)
        current_session_start: Current session start
        current_session_end: Current session end
        current_session_duration: Current session duration
        last_break_start: Last break start
        last_break_end: Last break end
        last_break_duration: Last break duration
    """
    if not task_based:
        warnings.warn(
            "Category-based layout (task_based=False) is deprecated and will be removed; "
            "the report pipeline always uses the project > task layout.",
            DeprecationWarning,
            stacklevel=2,
        )
    width = get_terminal_width()

    def sort_items(items):
        """Sort items by duration or score based on flags."""
        if sort_by_duration:
            return sorted(items, key=lambda x: x[1]["total_duration"], reverse=True)
        elif sort_by_score:
            return sorted(items, key=lambda x: x[1]["prod_score"], reverse=True)
        else:
            return sorted(items)

    # Only count real projects (exclude "No project assigned" sentinel)
    total_duration = sum(
        (data["total_duration"] for project, data in report_data.items() if project != NO_PROJECT),
        timedelta(0),
    )
    total_score = sum(
        data["prod_score"] for project, data in report_data.items() if project != NO_PROJECT
    )

    # Print SUMMARY at top
    print_report_summary(
        title=" Timesheet Report ",
        period=period,
        start_time=start_time,
        end_time=end_time,
        total_duration=total_duration,
        task_based=task_based,
        non_afk_time=non_afk_time,
        productive_time=productive_time,
        productive_task_time=productive_task_time,
        first_event_time=first_event_time,
        last_event_time=last_event_time,
        distracting_time=distracting_time,
        unscored_time=unscored_time,
        total_score=total_score,
        current_session_start=current_session_start,
        current_session_end=current_session_end,
        current_session_duration=current_session_duration,
        last_break_start=last_break_start,
        last_break_end=last_break_end,
        last_break_duration=last_break_duration,
        total_offline_time=total_offline_time or timedelta(0),
        afk_time=afk_time,
        wall_clock=None if counters is None else timedelta(seconds=counters.wall),
        total_time_all=total_time_all,
    )

    if not report_data:
        print("No activity found for the specified period.")

    if task_based:
        for project, p_data in sort_items(report_data.items()):
            p_duration = format_duration(p_data["total_duration"])
            p_score = f"({p_data['prod_score']:.2f})"
            # Omit "Project:" label for "No project assigned" for cleaner display
            if project == NO_PROJECT:
                p_line = f"▶ {project} {p_score}"
            else:
                p_line = f"▶ Project: {project.replace('.', ' -> ')} {p_score}"
            print(p_line.ljust(width - len(p_duration) - 2) + f" {p_duration}")

            if detail_level < 2:
                continue

            for task, t_data in sort_items(p_data["tasks"].items()):
                t_duration = format_duration(t_data["total_duration"])
                t_score = f"({t_data['prod_score']:.2f})"
                # Omit "Task:" label for "No task assigned" for cleaner display
                if task == "No task assigned":
                    t_line = f"  • {task} {t_score}"
                else:
                    t_line = f"  • Task: {task} {t_score}"
                print(t_line.ljust(width - len(t_duration) - 2) + f" {t_duration}")

                if detail_level < 3:
                    continue

                for cat, c_data in sort_items(t_data["categories"].items()):
                    c_duration = format_duration(c_data["total_duration"])
                    c_score = f"({c_data['prod_score']:.2f})"
                    c_line = f"    - {cat} {c_score}"
                    print(c_line.ljust(width - len(c_duration) - 2, ".") + f" {c_duration}")

                    if detail_level < 4:
                        continue

                    for app, a_data in sort_items(c_data["apps"].items()):
                        a_duration = format_duration(a_data["total_duration"])
                        a_score = f"({a_data['prod_score']:.2f})"
                        a_line = f"      - {app} {a_score}"

                        if "titles" in a_data and detail_level >= 5:
                            print(a_line.ljust(width - len(a_duration) - 2, " ") + f" {a_duration}")
                            for title, title_data in sort_items(a_data["titles"].items()):
                                title_duration = format_duration(title_data["total_duration"])
                                title_score = f"({title_data['prod_score']:.2f})"
                                clean_title = sanitize_title(title)
                                clean_title = truncate_title(clean_title, 90)
                                title_line = f"        - {title_score} {clean_title}"
                                print(
                                    title_line.ljust(width - len(title_duration) - 2, " ")
                                    + f" {title_duration}"
                                )
                        else:
                            print(a_line.ljust(width - len(a_duration) - 2, " ") + f" {a_duration}")

            print()
    else:
        for cat, c_data in sort_items(report_data.items()):
            c_duration = format_duration(c_data["total_duration"])
            c_score = f"({c_data['prod_score']:.2f})"
            c_line = f"▶ Category: {cat} {c_score}"
            print(c_line.ljust(width - len(c_duration) - 2) + f" {c_duration}")

            if detail_level < 2:
                continue

            for app, a_data in sort_items(c_data["apps"].items()):
                a_duration = format_duration(a_data["total_duration"])
                a_score = f"({a_data['prod_score']:.2f})"
                a_line = f"  • App: {app} {a_score}"
                print(a_line.ljust(width - len(a_duration) - 2) + f" {a_duration}")

                if detail_level >= 3 and "titles" in a_data:
                    for title, title_data in sort_items(a_data["titles"].items()):
                        title_duration = format_duration(title_data["total_duration"])
                        title_score = f"({title_data['prod_score']:.2f})"
                        clean_title = sanitize_title(title)
                        clean_title = truncate_title(clean_title, 90)
                        title_line = f"      • {title_score} {clean_title}"
                        print(
                            title_line.ljust(width - len(title_duration) - 2) + f" {title_duration}"
                        )

            print()

    # Print TOTALS at bottom
    # Calculate online time = active + afk
    online_time_for_totals = non_afk_time
    if afk_time:
        online_time_for_totals = (non_afk_time or timedelta(0)) + afk_time

    # Use provided break time (computed per-day in main.py from filtered slots)
    # Fall back to whole-period subtraction only if not provided (for backward compat/fallback)
    calculated_break_time = None
    if total_break is not None:
        calculated_break_time = total_break
    elif first_event_time and last_event_time:
        # Fallback: calculate break time from event window (legacy formula)
        # Break time = event window - worked time
        event_window = last_event_time - first_event_time
        worked_time = (online_time_for_totals or timedelta(0)) + (
            total_offline_time or timedelta(0)
        )
        calculated_break_time = event_window - worked_time
        if calculated_break_time < timedelta(0):
            calculated_break_time = timedelta(0)

    print_report_totals(
        total_time_all=online_time_for_totals or timedelta(0),
        total_productive_all=productive_task_time or timedelta(0),
        total_afk=afk_time,
        total_offline=total_offline_time,
        total_non_afk=non_afk_time or total_duration,
        total_break=calculated_break_time,
        first_event_time=first_event_time,
        last_event_time=last_event_time,
        productivity=productivity,
        counters=counters,
    )
