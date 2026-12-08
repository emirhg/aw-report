"""Rows for the untracked intervals, and merging the edited rows back into the entries of a file.

Intervals are rounded inward to whole seconds (the file has second precision), so a tagged entry
never covers tracked time. An entry belongs to a row when it has exactly the row's span. An entry
that only partly overlaps a row makes that row locked: it is shown and kept, but not edited.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from aw_report.timeclock.model import Entry, Row
from aw_report.timeclock.writer import account_problem, description_problem

ONE_SECOND = timedelta(seconds=1)


def _inward(start: datetime, end: datetime) -> tuple[datetime, datetime] | None:
    """The span rounded inward to whole seconds, or None when less than a second remains."""
    first = start.replace(microsecond=0)
    if first < start:
        first += ONE_SECOND
    last = end.replace(microsecond=0)
    if last <= first:
        return None
    return first, last


def build_rows(
    intervals: Iterable[tuple[datetime, datetime]], entries: Iterable[Entry]
) -> list[Row]:
    """One row per interval (rounded inward), in time order, matched against ``entries``."""
    entries = list(entries)
    rows: list[Row] = []
    for start, end in sorted(intervals):
        span = _inward(start, end)
        if span is None:
            continue
        first, last = span
        exact = next((e for e in entries if e.start == first and e.end == last), None)
        partly = any(e is not exact and e.start < last and e.end > first for e in entries)
        rows.append(
            Row(
                start=first,
                end=last,
                original=exact,
                account=exact.account if exact else "",
                description=exact.description if exact else "",
                locked=partly,
            )
        )
    return rows


def row_problem(row: Row) -> str | None:
    """Why the row's text cannot be saved, or None when it can."""
    if row.locked:
        return None
    if not row.account and row.description:
        return "a description needs an account"
    if row.account:
        return account_problem(row.account) or description_problem(row.description)
    return None


def merge(rows: Iterable[Row], entries: Iterable[Entry]) -> list[Entry]:
    """The entries after the edit: entries no row replaces, plus the rows' entries.

    A row replaces the entry of its span (cleared rows drop it). Locked rows keep their entries.
    Raises ValueError when a row cannot be saved (see row_problem).
    """
    rows = list(rows)
    for row in rows:
        problem = row_problem(row)
        if problem is not None:
            raise ValueError(f"{row.start:%H:%M:%S}-{row.end:%H:%M:%S}: {problem}")
    replaced = {(r.start, r.end) for r in rows if not r.locked and r.original is not None}
    kept = [e for e in entries if (e.start, e.end) not in replaced]
    added = [entry for entry in (r.entry() for r in rows) if entry is not None]
    return sorted([*kept, *added], key=lambda e: e.start)
