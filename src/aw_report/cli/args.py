"""
Command-line argument parsing for aw-report.

Provides argument reordering, flag parsing, and positional argument
disambiguation (period vs. search terms).
"""

import argparse
import os
import re
import sys

DEFAULT_CATEGORIES_FILE = os.path.expanduser("~/.config/activitywatch/aw-server/settings.json")


def reorder_arguments(argv: list[str]) -> list[str]:
    """Reorder arguments to put all optional arguments before positional ones.

    This allows flexible argument ordering like:
      aw-report :month --format timesheet Climb
      aw-report --format timesheet Climb :month
    Both get reordered to:
      aw-report --format timesheet Climb :month (flags first, then positional)

    CONTEXT: This function exists to support flexible CLI argument ordering,
    a UX feature that's harder to achieve with standard argparse conventions.
    The hard-coded value-taking-flag list below (lines 35-45) is a known
    fragility: adding new flags that take values requires manual updates here.
    A future refactor could replace this with a more robust argparse pattern
    (e.g., custom action classes or explicit value-flag metadata), but that's
    outside the scope of this extraction phase (behavior must be preserved).
    """
    if not argv:
        return argv

    optional_args = []
    positional_args = []

    i = 0
    while i < len(argv):
        arg = argv[i]

        # Check if this is an optional argument (starts with -)
        if arg.startswith("-"):
            optional_args.append(arg)
            # Check if the next arg is a value for this flag (not another flag, not a period)
            if (
                i + 1 < len(argv)
                and not argv[i + 1].startswith("-")
                and arg
                in [
                    "--project",
                    "--task",
                    "--app",
                    "--exclude-project",
                    "--exclude-task",
                    "--exclude-app",
                    "--categories",
                    "--min-score",
                    "--max-score",
                    "--detail-level",
                    "--task-id",
                    "--tail-tolerance",
                    "--afk-validation-tolerance",
                    "--day-start-hour",
                    "--source",
                    "--format",
                    "--timeclock",
                ]
            ):
                optional_args.append(argv[i + 1])
                i += 1
            i += 1
        else:
            # This is a positional argument
            positional_args.append(arg)
            i += 1

    # Return reordered: optional arguments first, then positional arguments
    return optional_args + positional_args


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Args:
        argv: Command-line arguments to parse (defaults to sys.argv[1:] if None)

    Returns:
        Parsed arguments as argparse.Namespace
    """
    if argv is None:
        argv = sys.argv[1:]

    # Reorder arguments to put optional args before positional ones
    reordered_argv = reorder_arguments(argv)

    parser = argparse.ArgumentParser(
        description="Generates a timesheet report from ActivityWatch data."
    )
    parser.add_argument(
        "args",
        nargs="*",
        help=(
            "Period (starts with :) and/or search/filter terms. Order doesn't matter. Examples: "
            ":today, Climb, :week Climb, Climb :week"
        ),
    )
    parser.add_argument(
        "--no-taskwarrior",
        action="store_true",
        help="Do not intersect with Taskwarrior events; report all activity.",
    )
    parser.add_argument(
        "--task-id",
        type=int,
        metavar="ID",
        help=(
            "Show only events for a specific TaskWarrior task ID (filters by UUID, skips window "
            "bucket)."
        ),
    )
    parser.add_argument(
        "--include-afk", action="store_true", help="Include AFK time in the report."
    )
    parser.add_argument(
        "--productivity",
        action="store_true",
        help=(
            "Classify the tracked time by window category as productive, unproductive or "
            "undefined (the TOTALS columns). Needs the categories file and window data; fails "
            "when either is missing."
        ),
    )
    parser.add_argument(
        "--seconds",
        action="store_true",
        help="Timesheet only: show every time with seconds (HH:MM:SS) instead of minutes.",
    )
    parser.add_argument(
        "--nanoseconds",
        action="store_true",
        help="Timesheet only: show every time with nanoseconds (HH:MM:SS.nnnnnnnnn), "
        "one value per line.",
    )
    parser.add_argument(
        "--exclude-afk",
        action="store_true",
        help="Exclude AFK periods from the timeline report (default: shown as AFK slots).",
    )
    parser.add_argument(
        "--categories",
        type=str,
        default=DEFAULT_CATEGORIES_FILE,
        help=f"Path to categories JSON file (default: {DEFAULT_CATEGORIES_FILE}).",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        help="Filter out and do not display categories with a score below this value.",
    )
    parser.add_argument(
        "--max-score",
        type=float,
        help="Filter out and do not display categories with a score above this value.",
    )
    parser.add_argument(
        "--project",
        type=str,
        action="append",
        metavar="PATTERN",
        help="Filter: show only entries whose project matches PATTERN (partial, repeatable = OR). "
        "PATTERN may also be a TaskWarrior task ID or UUID, which resolves to that task's project.",
    )
    parser.add_argument(
        "--task",
        type=str,
        action="append",
        metavar="PATTERN",
        help="Filter: show only entries whose task matches PATTERN. "
        "PATTERN may also be a TaskWarrior task ID or UUID, which resolves to that task's name.",
    )
    parser.add_argument(
        "--app",
        type=str,
        action="append",
        metavar="PATTERN",
        help="Filter: show only entries whose app matches PATTERN.",
    )
    parser.add_argument(
        "--exact",
        action="store_true",
        help="Use exact (case-insensitive) matching for --project/--task/--app filters.",
    )
    parser.add_argument(
        "--exclude-project",
        type=str,
        action="append",
        metavar="NAME",
        help="Exclude projects with this exact name (repeatable).",
    )
    parser.add_argument(
        "--exclude-task",
        type=str,
        action="append",
        metavar="NAME",
        help="Exclude tasks with this exact name (repeatable).",
    )
    parser.add_argument(
        "--exclude-app",
        type=str,
        action="append",
        metavar="NAME",
        help="Exclude apps with this exact name (repeatable).",
    )
    parser.add_argument(
        "--format",
        choices=["timeline", "timesheet"],
        default="timeline",
        help=(
            "Report layout: timeline (default) or timesheet (per-day check-in/out, active hours "
            "and per-task totals, text). timesheet reads taskwarrior only and works with "
            "--by-day, --by-week, --by-month and --by-year."
        ),
    )
    parser.add_argument(
        "--source",
        default=None,
        metavar="ROLES",
        help=(
            "Data to read, comma-separated: tasks, afk, window (default: tasks,afk). "
            "Example: --source tasks reports tracked task time only, without AFK or windows."
        ),
    )
    parser.add_argument(
        "--timeclock",
        default=None,
        metavar="FILE",
        help=(
            "With --format timesheet: an hledger timeclock file written by aw-tag-untracked. "
            "Its entries take over the inactive time they cover, and are shown as task rows "
            "(account = project, description = task); a project filter can hide them."
        ),
    )
    parser.add_argument(
        "--detail-level",
        type=int,
        default=2,
        choices=[1, 2, 3, 4, 5],
        metavar="N",
        help="Report depth: 1=Project, 2=+Task (default), 3=+Category, 4=+App, 5=+Title.",
    )
    grouping_group = parser.add_mutually_exclusive_group()
    grouping_group.add_argument(
        "--by-project",
        action="store_true",
        help="Group by project (hierarchical report).",
    )
    grouping_group.add_argument(
        "--by-day",
        action="store_true",
        help="Group by day (consolidate to one line per project per day).",
    )
    grouping_group.add_argument(
        "--by-week",
        action="store_true",
        help="Group by ISO week (Mon-Sun).",
    )
    grouping_group.add_argument(
        "--by-month",
        action="store_true",
        help="Group by calendar month.",
    )
    grouping_group.add_argument(
        "--by-year",
        action="store_true",
        help="Group by calendar year.",
    )

    # Session-merging consolidation flag (orthogonal to period grouping)
    parser.add_argument(
        "--consolidate",
        action="store_true",
        help=(
            "Consolidate sessions: merge consecutive sessions of the same task (even with gaps) "
            "unless interrupted by another task. Works with --by-day/week/month/year flags. "
            "Automatically enabled for --by-project (hierarchical view)."
        ),
    )

    parser.add_argument(
        "--exclude-non-project",
        action="store_true",
        help="Exclude events not linked to any project/task (old behavior).",
    )
    parser.add_argument(
        "--exclude-offline",
        action="store_true",
        help="Exclude OFFLINE-tagged TaskWarrior task durations from the report (default: shown).",
    )
    parser.add_argument(
        "--sort-by-duration",
        action="store_true",
        help="Sort categories/projects by duration (descending) instead of by score.",
    )
    parser.add_argument(
        "--sort-alphabetically",
        action="store_true",
        help="Sort categories/projects alphabetically instead of by productivity score (default).",
    )
    parser.add_argument(
        "--deduplicate-categories",
        action="store_true",
        help=(
            "Collapse repeated categories within a slot (old behaviour). Default: show "
            "categories in timeline order."
        ),
    )
    parser.add_argument(
        "--exclude-online",
        action="store_true",
        help=(
            "Exclude online time reporting for OFFLINE tasks (omits window event queries as "
            "optimization)."
        ),
    )
    parser.add_argument(
        "--tail-tolerance",
        type=float,
        default=10.0,
        help=(
            "When OFFLINE task ends within N seconds after last AFK event, extend online time to "
            "cover the tail (reduces spurious offline noise). Default: 10s, set to 0 to disable."
        ),
    )
    parser.add_argument(
        "--afk-validation-tolerance",
        type=float,
        default=10.0,
        help=(
            "When validating AFK data against window events, check if task/AFK times are within "
            "N seconds of each other. If matched tightly, query window bucket to confirm true "
            "offline (no window events = offline). Default: 10s."
        ),
    )
    parser.add_argument(
        "--day-start-hour",
        type=int,
        choices=range(24),
        default=None,
        metavar="HOUR",
        help=("Hour when a logical day starts (0-23; default 0 = midnight, or the config value)."),
    )
    return parser.parse_args(reordered_argv)


def parse_positional_args(args_list: list[str]) -> tuple[str, str | None]:
    """Parse positional arguments to separate period from search terms.

    Period specifications:
    - Start with ':' (e.g., :today, :week)
    - Or are ISO dates (e.g., 2026-05-06, 2026-05-06T10:00)
    Other arguments are treated as search/filter terms.

    Args:
        args_list: List of positional arguments to parse

    Returns:
        Tuple of (period, search_term) where period is always a string and
        search_term is None if not provided
    """
    period = ":today"  # Default
    search_term = None

    if not args_list:
        return period, search_term

    # Regex to match ISO dates (YYYY-MM-DD with optional time)
    iso_date_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}(T| |$)")

    # Find period (starts with ':' or is an ISO date)
    period_args = [arg for arg in args_list if arg.startswith(":") or iso_date_pattern.match(arg)]
    if period_args:
        period = period_args[0]  # Use first period specification

    # Find search terms (everything that's not a period)
    search_terms = [
        arg for arg in args_list if not arg.startswith(":") and not iso_date_pattern.match(arg)
    ]
    if search_terms:
        search_term = search_terms[0]  # Use first search term as the main one

    return period, search_term
