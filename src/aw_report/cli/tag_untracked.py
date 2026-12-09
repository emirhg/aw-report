"""aw-tag-untracked: label the inactive time of a period with an account and a description.

Usage:
    aw-tag-untracked [PERIOD] [--in FILE] [--out FILE]

The inactive time of PERIOD (AFK periods and the gaps between them, from the AFK bucket only)
is shown in an interactive editor. Each one can get an account (the project) and a description
(the task). The result is written as an hledger timeclock file: the entries that were already in
--in, with the edited slots replaced or removed. Without --out the file goes to stdout. The
editor needs a terminal, even when the output is redirected: it uses /dev/tty.

Exit status: 0 saved (or nothing to tag), 1 error or discarded, 130 aborted with Ctrl-C.
"""

import argparse
import os
import shutil
import sys
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING

from aw_report.core.buckets import BucketIds
from aw_report.core.single_instance import AlreadyRunningError, single_instance
from aw_report.exceptions import TwReportError
from aw_report.timeclock import (
    Entry,
    Screen,
    TimeclockError,
    build_rows,
    format_timeclock,
    merge,
    parse_timeclock,
    run_editor,
)

if TYPE_CHECKING:
    from aw_report.core.aw_http import ActivityWatchClient

SessionFactory = Callable[[], AbstractContextManager[Screen]]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aw-tag-untracked",
        description="Tag the inactive time of a period with an account and a description.",
    )
    parser.add_argument(
        "period",
        nargs="*",
        default=[":today"],
        help="Period token or date/datetime range (default: :today).",
    )
    parser.add_argument(
        "--in",
        dest="input_path",
        metavar="FILE",
        help="Existing timeclock file: its entries are kept and shown as previous values.",
    )
    parser.add_argument(
        "--out",
        dest="output_path",
        metavar="FILE",
        help="Where to write the timeclock file (default: stdout).",
    )
    return parser


def _write(text: str, path: str | None) -> None:
    """Write the text to stdout, or atomically to ``path`` (which may be the --in file)."""
    if path is None:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    target = Path(path)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent.resolve(), prefix=".aw-tag-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        if target.exists():
            shutil.copymode(target, temporary)
        os.replace(temporary, target)
    except BaseException:
        os.unlink(temporary)
        raise


def _read_existing(path: str | None, tz: tzinfo) -> list[Entry]:
    """The entries of the --in file, or none when no file was given."""
    if path is None:
        return []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise TwReportError(f"cannot read {path}: {error.strerror}") from error
    return parse_timeclock(text, tz)


def _fetch_intervals(
    client: ActivityWatchClient,
    buckets: BucketIds,
    start: datetime,
    end: datetime,
    day_start_hour: int,
    tz: tzinfo,
) -> list[tuple[datetime, datetime]]:
    """The inactive intervals of the period (AFK periods and gaps), from the AFK bucket alone.

    Taskwarrior is not read: a task does not change what is inactive.
    """
    from aw_report.core.aw_events import AFKEvent
    from aw_report.core.events import fetch_events
    from aw_report.core.timeslot_builder import build_timeslot_timeline
    from aw_report.pipeline.processors import merge_overlapping_afk_periods
    from aw_report.pipeline.untracked import inactive_intervals

    afk = fetch_events(client, buckets.afk, start, end, event_cls=AFKEvent)
    afk = [event for event in afk if start <= event.timestamp < end]
    afk = merge_overlapping_afk_periods(afk)
    slots = build_timeslot_timeline(
        afk_events=afk,
        window_events=[],
        task_events=[],
        day_start_hour=day_start_hour,
        tz=tz,
    )
    # The editor shows the rows' own clock times, so they are converted to the report zone here
    return [
        (begin.astimezone(tz), finish.astimezone(tz)) for begin, finish in inactive_intervals(slots)
    ]


def run(argv: list[str] | None, session_factory: SessionFactory) -> int:
    """Run the tool; returns the exit status. ``session_factory`` gives the editor its screen."""
    from aw_report.config import load_user_config, resolve_settings
    from aw_report.core.aw_http import ActivityWatchClient
    from aw_report.core.buckets import resolve_buckets
    from aw_report.core.period import local_zoneinfo, parse_period

    args = _build_parser().parse_args(argv)
    period = " ".join(args.period) if args.period else ":today"
    try:
        user_config = load_user_config()
        buckets = resolve_buckets(user_config.get("buckets"))
        settings = resolve_settings(user_config=user_config)
        tz = local_zoneinfo(settings.timezone)
        start, end = parse_period(period, settings.day_start_hour, tz=tz)
        existing = _read_existing(args.input_path, tz)
    except (TwReportError, TimeclockError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    client = ActivityWatchClient(
        "aw-tag-untracked", host=settings.aw_host, port=str(settings.aw_port)
    )
    intervals = _fetch_intervals(client, buckets, start, end, settings.day_start_hour, tz)
    if not intervals:
        print(f"No inactive time in {period}: nothing to tag.", file=sys.stderr)
        return 0

    rows = build_rows(intervals, existing)
    try:
        with session_factory() as screen:
            edited = run_editor(rows, screen)
    except OSError as error:
        print(f"Error: the editor needs a terminal ({error.strerror})", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Aborted: nothing written.", file=sys.stderr)
        return 130
    if edited is None:
        print("Discarded: nothing written.", file=sys.stderr)
        return 1

    # The editor validated every row before saving, so merge and format cannot fail here
    text = format_timeclock(merge(edited, existing), tz)
    try:
        _write(text, args.output_path)
    except OSError as error:
        print(f"Error: cannot write {args.output_path}: {error.strerror}", file=sys.stderr)
        return 1
    return 0


def _terminal() -> AbstractContextManager[Screen]:
    """The real editor screen: the curses session on /dev/tty."""
    from aw_report.timeclock.screen import curses_session

    return curses_session()


def main(argv: list[str] | None = None, *, session_factory: SessionFactory | None = None) -> int:
    """The console entry point. ``session_factory`` is the test seam for the terminal."""
    try:
        with single_instance("aw-tag-untracked"):
            return run(argv, session_factory or _terminal)
    except AlreadyRunningError:
        print("Another aw-tag-untracked is already running, quitting.", file=sys.stderr)
        return 1
