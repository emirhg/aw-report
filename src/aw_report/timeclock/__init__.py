"""Timeclock (hledger format) entries for untracked time: parse, write, and the tagging rules.

The package is self-contained: it imports only the standard library, never ``aw_report``.
See docs/TIMECLOCK_TAGGING.md.
"""

from aw_report.timeclock.editor import Screen, handle_key, new_state, render, run_editor
from aw_report.timeclock.keys import Key, KeyEvent
from aw_report.timeclock.model import Entry, Row, RowStatus, TimeclockError
from aw_report.timeclock.parser import parse_timeclock
from aw_report.timeclock.tagging import build_rows, merge, row_problem
from aw_report.timeclock.writer import format_timeclock

__all__ = [
    "Entry",
    "Key",
    "KeyEvent",
    "Row",
    "RowStatus",
    "Screen",
    "TimeclockError",
    "build_rows",
    "format_timeclock",
    "handle_key",
    "merge",
    "new_state",
    "parse_timeclock",
    "render",
    "row_problem",
    "run_editor",
]
