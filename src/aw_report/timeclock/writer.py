"""Write timeclock entries in the hledger format (see parser.py for the accepted syntax)."""

from collections.abc import Iterable
from datetime import tzinfo

from aw_report.timeclock.model import Entry, TimeclockError


def account_problem(account: str) -> str | None:
    """Why ``account`` cannot be written, or None when it is fine."""
    if not account.strip():
        return "an account is required"
    if account != account.strip():
        return "the account must not start or end with spaces"
    if "  " in account or "\t" in account or "\n" in account:
        return "the account must not contain two spaces in a row, tabs or line breaks"
    return None


def description_problem(description: str) -> str | None:
    """Why ``description`` cannot be written, or None when it is fine."""
    if "\n" in description or "\t" in description:
        return "the description must be on one line and contain no tabs"
    return None


def format_timeclock(entries: Iterable[Entry], tz: tzinfo) -> str:
    """The entries as timeclock text, in start order, one ``i``/``o`` pair per entry.

    Times are written in ``tz``. Raises TimeclockError for an entry that cannot be written.
    """
    lines: list[str] = []
    for entry in sorted(entries, key=lambda e: e.start):
        problem = account_problem(entry.account) or description_problem(entry.description)
        if problem is not None:
            raise TimeclockError(f"cannot write {entry.account!r}: {problem}")
        start = entry.start.astimezone(tz)
        end = entry.end.astimezone(tz)
        head = f"i {start:%Y-%m-%d %H:%M:%S}  {entry.account}"
        lines.append(f"{head}  {entry.description}" if entry.description else head)
        lines.append(f"o {end:%Y-%m-%d %H:%M:%S}")
    return "".join(f"{line}\n" for line in lines)
