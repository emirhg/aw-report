"""The timeclock tagging, report side: inactive time, and the file applied to the timesheet pieces.

Inactive time is a fact of the AFK bucket alone: the AFK periods plus the untracked gaps between
AFK events. Taskwarrior does not change it. The tagger offers these intervals, and the timesheet
applies the entries of the file to the inactive pieces of its slots: time inside an entry becomes a
tagged piece, which leaves the task rows and Tracked, so no time is counted twice.
"""

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime

from aw_report.core.filtering import NO_TASK
from aw_report.core.report_slot import ReportTimelineSlot
from aw_report.pipeline.timesheet_render import MachineSlot
from aw_report.timeclock import Entry

Interval = tuple[datetime, datetime]
INACTIVE_STATES = ("afk", "untracked")


def account_to_project(account: str) -> str:
    """The project name of an account: colons become dots, as in the existing project names."""
    return account.replace(":", ".")


def inactive_intervals(slots: Iterable[ReportTimelineSlot]) -> list[Interval]:
    """The inactive slots (AFK or untracked gap, whatever task runs) as merged, sorted intervals.

    Touching intervals merge, so an AFK period that runs into a gap is one interval.
    """
    spans = sorted((slot.start, slot.end) for slot in slots if slot.afk_state in INACTIVE_STATES)
    merged: list[Interval] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def apply_timeclock(machine: Iterable[MachineSlot], entries: Iterable[Entry]) -> list[MachineSlot]:
    """The machine pieces with the timeclock entries applied to the inactive time.

    Each inactive piece is cut at the entries' boundaries. Time inside an entry becomes a tagged
    piece named after the entry (account as project, description as task), with no events, so it
    leaves the task rows and Tracked. Time outside every entry keeps its own data. Other pieces
    are kept as they are.
    """
    ordered = sorted(entries, key=lambda entry: entry.start)
    pieces: list[MachineSlot] = []
    for piece in machine:
        if piece.inactive:
            pieces.extend(_split(piece, ordered))
        else:
            pieces.append(piece)
    return pieces


def _split(piece: MachineSlot, entries: list[Entry]) -> list[MachineSlot]:
    """The pieces of one inactive slot, cut where the entries start and end."""
    overlapping = [
        (index, entry)
        for index, entry in enumerate(entries)
        if entry.start < piece.end and entry.end > piece.start
    ]
    if not overlapping:
        return [piece]
    cuts = sorted(
        {piece.start, piece.end}
        | {max(entry.start, piece.start) for _, entry in overlapping}
        | {min(entry.end, piece.end) for _, entry in overlapping}
    )
    whole = (piece.end - piece.start).total_seconds()
    pieces: list[MachineSlot] = []
    for begin, finish in zip(cuts, cuts[1:], strict=False):
        share = (finish - begin).total_seconds() / whole
        owner = next(
            (
                (index, entry)
                for index, entry in overlapping
                if entry.start <= begin and finish <= entry.end
            ),
            None,
        )
        if owner is None:
            pieces.append(
                replace(piece, start=begin, end=finish, active_seconds=piece.active_seconds * share)
            )
            continue
        index, entry = owner
        pieces.append(
            MachineSlot(
                start=begin,
                end=finish,
                active_seconds=piece.active_seconds * share,
                has_events=False,
                has_afk_state=piece.has_afk_state,
                inactive=True,
                project=account_to_project(entry.account),
                title=entry.description or NO_TASK,
                task_key=("entry", index),
                tagged=True,
            )
        )
    return pieces
