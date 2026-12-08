"""Data model of the timeclock package: entries of an hledger-style timeclock file, and editor rows.

This package imports only the standard library. It must not import from ``aw_report`` (the report
side adapts it; see ``pipeline/untracked.py``), so that it can be extracted later.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

RowStatus = Literal["new", "changed", "unchanged", "removed", "empty", "locked"]


class TimeclockError(ValueError):
    """A timeclock file or a row that cannot be used. ``line`` is the 1-based line, when known."""

    def __init__(self, message: str, line: int | None = None) -> None:
        self.line = line
        super().__init__(f"line {line}: {message}" if line is not None else message)


@dataclass(frozen=True)
class Entry:
    """One timeclock pair: the interval from ``start`` to ``end`` (aware, local time)."""

    start: datetime
    end: datetime
    account: str
    description: str = ""


@dataclass
class Row:
    """One untracked interval shown in the editor, with the account and description being edited.

    ``original`` is the entry of the file that has exactly this span, if any. ``locked`` is True
    when another entry only partly overlaps the span: such a row is shown but not edited.
    """

    start: datetime
    end: datetime
    original: Entry | None = None
    account: str = ""
    description: str = ""
    locked: bool = False

    @property
    def status(self) -> RowStatus:
        if self.locked:
            return "locked"
        if not self.account:
            return "removed" if self.original is not None else "empty"
        if self.original is None:
            return "new"
        if (self.account, self.description) == (self.original.account, self.original.description):
            return "unchanged"
        return "changed"

    def entry(self) -> Entry | None:
        """The entry this row produces, or None when the row is empty, removed or locked."""
        if self.locked or not self.account:
            return None
        return Entry(self.start, self.end, self.account, self.description)
