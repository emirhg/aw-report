# Timeclock tagging of untracked time

Status: implemented. User-facing usage is in README.md, "Tagging inactive time". This file
records the design and the decisions behind it.

## Goal

Inactive time (AFK periods and the gaps between AFK events of a day) is not tracked on its own. Label part
of it with an account and a description (a site visit, work away from the machine) so that it can
be billed. Two tools:

- `aw-tag-untracked` (writer and interactive editor, `src/aw_report/cli/tag_untracked.py`, entry
  point in `pyproject.toml`, development wrapper `bin/aw-tag-untracked`).
- `aw-report --format timesheet --timeclock FILE` (reader, `cli/main.py` and
  `pipeline/timesheet_render.py`). It only reads the file.

## Decisions

- **Format**: hledger timeclock. `i YYYY-MM-DD HH:MM:SS  Account:Sub  Description` and
  `o YYYY-MM-DD HH:MM:SS`, local time, second precision. Account and description are separated by
  two spaces or a tab. Blank lines and `#`, `;`, `*` comments are skipped. Unclosed `i` lines,
  overlapping entries, and an `o` without `i` are errors, with the line number.
- **What is tagged**: the inactive intervals, from the AFK bucket alone: AFK periods and the
  untracked gaps between AFK events of a day. Taskwarrior is not read by the tagger, so a task never
  changes what is offered. Touching intervals are one row. They are rounded inward to whole seconds.
- **The file takes over**: inside an entry the time is tagged. It leaves the task rows and Tracked,
  and it is not counted again as Inactive or Untracked. A task running inside a tagged stretch loses
  that time. Time outside every entry keeps its own data. Entries outside inactive time are ignored.
- **Tracked** = the tagged time, plus the time of the shown task and AFK pieces with events. A
  shown tagged stretch is tracked work: it leaves Inactive and the task rows, so no time is counted
  twice. Tracked time, including `+OFFLINE` tasks, is not billed (offline billability is deferred).
- **Inactive** (timesheet) = the untagged AFK and gap time. A tagged stretch whose project is
  excluded by the filter falls back to Inactive. Inactive and Untracked both include the gaps;
  Untracked is the empty time, Inactive is the machine being away.
- **Untracked** = wall clock minus Tracked, so Tracked + Untracked = Wall Clock.
- **Filters**: `--project` and the config's `exclude_projects` apply to all tracked time. They decide
  which tasks and tagged entries count in Tracked and show as rows; an excluded tagged stretch falls
  back to Inactive and Untracked.
- **Inactive** (timesheet) = the untagged AFK and gap time. Inactive and Untracked both include the
  gaps; Untracked is the empty time, Inactive is the machine being away.
- **Project names**: colons in the account become dots (`Climb:Higuera` -> `Climb.Higuera`).
- **Output**: `--in` keeps every entry of the file that is not replaced. A row is replaced when an
  entry has exactly its span. Clearing a row's account removes its entry. The output is sorted by
  start. `--out` may be the `--in` file: it is written to a temporary file in the same directory and
  moved into place. Without `--out` the file goes to stdout.
- **Locked rows**: a row that an entry only partly overlaps is shown, marked `locked`, and not
  editable. Its entries are kept as they are.
- **Editor keys**: Tab and Enter move to the next field, Shift-Tab to the previous one, Up and Down
  to another editable slot, Left, Right, Home, End, Backspace and Delete edit the text, Ctrl-S
  saves, Esc twice discards, Ctrl-C aborts (exit status 130). Save refuses a row with a problem and
  moves to it.
- **Terminal**: `curses` (standard library, Linux and macOS). The editor needs a terminal even when
  the output is redirected: `curses_session` points file descriptors 0 and 1 at `/dev/tty` and
  restores them. Without a terminal the tool exits 1 with a message.
- **Timesheet**: with `--timeclock` the default sources are `tasks,afk` (the inactive time needs the
  AFK data), so the period span is the machine's day. An explicit `--source` without `afk` is an
  error. The third line of each period is Untracked and Inactive. Task rows come from the
  machine pieces: the primary task of each slot, so overlapping tasks count once, and Count is the
  number of distinct tasks. Untracked is the empty time minus the tagged time, so each stretch of
  time is counted once: Tracked + Untracked = Wall Clock.

## Module layout

- `src/aw_report/timeclock/`: standard library only, no import of `aw_report` outside the package
  (checked by `tests/unit/timeclock/test_isolation.py`), so it can be extracted later.
  - `model.py`: `Entry`, `Row` (status: new, changed, unchanged, removed, empty, locked),
    `TimeclockError`.
  - `parser.py`: `parse_timeclock(text, tz)`.
  - `writer.py`: `format_timeclock(entries, tz)`, `account_problem`, `description_problem`.
  - `tagging.py`: `build_rows(intervals, entries)`, `merge(rows, entries)`, `row_problem`.
  - `editor.py`: `EditorState`, `handle_key` (pure), `render` (pure, ASCII), `run_editor(rows,
    screen)`. The `Screen` protocol is the injection point: tests pass scripted keys.
  - `keys.py`: `Key` events and the decoding of typed text.
  - `screen.py`: `CursesScreen` and `curses_session` (the only code that touches a terminal).
- `src/aw_report/pipeline/untracked.py`: the report side: `inactive_intervals(slots)`,
  `apply_timeclock(machine, entries)`, `account_to_project`.
- `src/aw_report/cli/tag_untracked.py`: the writer CLI. Its `session_factory` argument is the test
  seam for the terminal.

## Tests

- Unit: `tests/unit/timeclock/` (parser, writer, tagging, editor with scripted keys, keys, screen
  with a fake curses module and a real pseudo-terminal), `tests/unit/test_untracked.py`,
  `tests/unit/test_timesheet_render.py::TestMachinePieces`.
- Characterization: `tests/characterization/test_cli_tag_untracked.py` (stdout and file output,
  merging, removal, errors, timezone, the default terminal seam) and
  `tests/characterization/test_cli_timesheet_timeclock.py` (tagged time in the report, the override
  of task time, filters, errors).

## Deferred

- Billing for `+OFFLINE` tracked tasks (needs the offline rule for task time).
- Editing slot boundaries (the boundaries come from the AFK gaps and are read-only).
- Windows: `curses` is not in the standard library there.
- Time before the first and after the last AFK event of a day is not untracked, so it cannot be
  tagged. This is the existing definition in `core/afk_gaps.py`.

## Known issues that touch this work

- `BUG(period-header-date)` in `src/aw_report/pipeline/report_render.py`: the timeline header shows
  UTC dates in the evening. Timeclock output uses local dates.
- The timesheet's Tracked line counts the time of every slot that carries an event of the selected
  sources, AFK included (CLAUDE.md section 4). With `--timeclock` the AFK slots are selected, so
  Tracked includes the not-AFK time of the machine.
