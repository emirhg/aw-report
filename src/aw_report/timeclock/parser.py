"""Parse an hledger timeclock file.

Accepted lines (the date and time are local, with no zone):

    i YYYY-MM-DD HH:MM[:SS]  Account:Sub-account  Description
    o YYYY-MM-DD HH:MM[:SS]

An ``i`` line must be followed by its ``o`` line. The account and the description are separated by
two or more spaces (or a tab); the description may be left out. Blank lines and lines that start
with ``#``, ``;`` or ``*`` are comments. Anything else is an error, with its line number.
"""

import re
from datetime import datetime, tzinfo

from aw_report.timeclock.model import Entry, TimeclockError

_DATE_TIME = re.compile(
    r"(?P<date>\d{4}[-/]\d{2}[-/]\d{2})\s+(?P<time>\d{2}:\d{2}(?::\d{2})?)(?:\s+(?P<rest>.*))?$"
)
_SEPARATOR = re.compile(r"\t|\s{2,}")
_COMMENT_START = ("#", ";", "*")


def _moment(date_text: str, time_text: str, tz: tzinfo, line: int) -> datetime:
    """A local datetime from the file's date and time text."""
    date_part = date_text.replace("/", "-")
    pieces = time_text.split(":")
    if len(pieces) == 2:
        pieces.append("0")
    try:
        year, month, day = (int(p) for p in date_part.split("-"))
        hour, minute, second = (int(p) for p in pieces)
        return datetime(year, month, day, hour, minute, second, tzinfo=tz)
    except ValueError as error:
        raise TimeclockError(f"invalid date or time: {date_text} {time_text}", line) from error


def _account_and_description(rest: str | None) -> tuple[str, str]:
    """Split the text after the time into account and description (empty when missing)."""
    if not rest:
        return "", ""
    parts = _SEPARATOR.split(rest.strip(), maxsplit=1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def parse_timeclock(text: str, tz: tzinfo) -> list[Entry]:
    """The entries of ``text`` in file order, validated: pairs closed, no overlaps, end after start.

    Raises TimeclockError with the line number for the first problem found.
    """
    entries: list[Entry] = []
    opened: tuple[datetime, str, str, int] | None = None  # start, account, description, line
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if not line.strip() or line.startswith(_COMMENT_START):
            continue
        directive = line[0]
        if directive not in ("i", "o"):
            raise TimeclockError(f"unknown directive {line.split()[0]!r}", number)
        match = _DATE_TIME.match(line[1:].lstrip())
        if match is None:
            raise TimeclockError("expected a date and a time after the directive", number)
        moment = _moment(match["date"], match["time"], tz, number)
        if directive == "i":
            if opened is not None:
                raise TimeclockError(
                    f"'i' while the entry of line {opened[3]} is still open", number
                )
            account, description = _account_and_description(match["rest"])
            if not account:
                raise TimeclockError("'i' needs an account", number)
            opened = (moment, account, description, number)
            continue
        if opened is None:
            raise TimeclockError("'o' without a matching 'i'", number)
        start, account, description, _ = opened
        if moment <= start:
            raise TimeclockError("the check-out is not after the check-in", number)
        entries.append(Entry(start, moment, account, description))
        opened = None
    if opened is not None:
        raise TimeclockError("unclosed 'i' entry (no matching 'o')", opened[3])
    _check_no_overlap(entries)
    return entries


def _check_no_overlap(entries: list[Entry]) -> None:
    """Entries must not overlap. Entries carry no line numbers, so the error names their times."""
    ordered = sorted(entries, key=lambda e: e.start)
    for earlier, later in zip(ordered, ordered[1:], strict=False):
        if later.start < earlier.end:
            raise TimeclockError(
                f"entry starting {later.start:%Y-%m-%d %H:%M:%S} overlaps the entry starting "
                f"{earlier.start:%Y-%m-%d %H:%M:%S}"
            )
