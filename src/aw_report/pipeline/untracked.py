"""The report side of the timeclock tagging: untracked intervals, and tagged entries as events.

The timeclock package stays independent of the report. This module turns the untracked slots of a
period into intervals, and the entries of a timeclock file into events that the timesheet already
knows how to clip, group and total. Billable time is the tagged time inside the untracked
intervals; tagged time never counts inside tracked (task) time.
"""

from collections.abc import Iterable
from datetime import datetime

from aw_report.core.event import Event
from aw_report.core.filtering import NO_TASK
from aw_report.core.report_slot import ReportTimelineSlot
from aw_report.timeclock import Entry

Interval = tuple[datetime, datetime]


def account_to_project(account: str) -> str:
    """The project name of an account: colons become dots, as in the existing project names."""
    return account.replace(":", ".")


def untracked_intervals(slots: Iterable[ReportTimelineSlot]) -> list[Interval]:
    """The untracked slots (no AFK state covers them, no task) as merged, sorted intervals."""
    spans = sorted(
        (slot.start, slot.end)
        for slot in slots
        if slot.afk_state == "untracked" and slot.task_event is None
    )
    merged: list[Interval] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def tagged_events(entries: Iterable[Entry], intervals: Iterable[Interval]) -> list[Event]:
    """The entries clipped to the untracked intervals, as events for the timesheet.

    Each piece keeps the entry's project (its account, as a dotted name) and task (its description,
    or NO_TASK). Time outside the intervals is ignored.
    """
    intervals = list(intervals)
    events: list[Event] = []
    for entry in entries:
        project = account_to_project(entry.account)
        title = entry.description or NO_TASK
        for start, end in intervals:
            begin, finish = max(entry.start, start), min(entry.end, end)
            if finish > begin:
                events.append(
                    Event(
                        timestamp=begin,
                        duration=finish - begin,
                        data={"project": project, "title": title},
                    )
                )
    return events
