"""Characterization tests for `aw-report --format timesheet --timeclock FILE`.

The fake ActivityWatch has an untracked gap 10:00-13:00 (UTC) on DAY, and the timeclock file tags
it. A tagged stretch is tracked time (Tracked) and a task row, unless the project filter excludes
it; then it falls back to Inactive and Untracked.
"""

import re
from datetime import UTC, datetime

from tests.characterization.test_cli_golden import (  # noqa: F401  (autouse fixture re-exported)
    DAY,
    HOST,
    deterministic_environment,
    run_cli,
)
from tests.support.fake_aw import FakeActivityWatchClient, make_event

AFK = f"aw-watcher-afk_{HOST}"
TASKS = f"aw-watcher-taskwarrior_{HOST}"
TAGGED = "i 2026-08-30 10:00:00  Climb:Higuera  Site visit\no 2026-08-30 13:00:00\n"


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 8, 30, hour, minute, tzinfo=UTC)


def gap_client():
    return FakeActivityWatchClient(
        {
            AFK: [
                make_event(_utc(9), 60, {"status": "not-afk"}),
                make_event(_utc(13), 60, {"status": "not-afk"}),
            ],
            TASKS: [],
        }
    )


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_the_tagged_gap_is_tracked_for_the_day_and_in_the_totals(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, _err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", path, DAY],
        gap_client(),
    )
    assert code == 0
    # the tagged hour is tracked time: 2 h active + 3 h tagged, nothing untracked or inactive
    assert "Tracked: 05:00 | Untracked: 00:00 | Inactive: 00:00" in out
    assert "Billable" not in out
    assert "Site visit" in out and "Climb.Higuera" in out


def test_the_default_sources_include_afk_when_a_timeclock_is_given(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    client = gap_client()
    run_cli(monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], client)
    assert {call["bucket_id"] for call in client.calls} == {AFK, TASKS}


def test_without_a_timeclock_the_gap_is_untracked_and_inactive(monkeypatch, capsys):
    out, code, _err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--source", "tasks,afk", DAY],
        gap_client(),
    )
    assert code == 0
    assert "Site visit" not in out
    assert "Tracked: 02:00 | Untracked: 03:00 | Inactive: 03:00" in out


def test_entries_outside_the_inactive_time_are_ignored(monkeypatch, capsys, tmp_path):
    text = TAGGED + ("i 2026-08-30 09:10:00  Other  Inside tracked time\no 2026-08-30 09:20:00\n")
    path = write(tmp_path, "tag.timeclock", text)
    out, code, _err = run_cli(
        monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], gap_client()
    )
    assert code == 0
    assert "Tracked: 05:00 | Untracked: 00:00 | Inactive: 00:00" in out
    assert "Inside tracked time" not in out


def test_the_project_filter_hides_a_tagged_stretch_and_gives_it_back_to_inactive(
    monkeypatch, capsys, tmp_path
):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, _err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", path, "--project", "Office", DAY],
        gap_client(),
    )
    assert code == 0
    assert "Site visit" not in out
    # the excluded tagged hour is no longer tracked: it falls back to Inactive and Untracked
    assert "Tracked: 02:00 | Untracked: 03:00 | Inactive: 03:00" in out


def test_a_timeclock_needs_the_timesheet_format(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, err = run_cli(monkeypatch, capsys, ["--timeclock", path, DAY], gap_client())
    assert code == 1
    assert "--timeclock applies to --format timesheet only" in err


def test_a_timeclock_needs_the_afk_source(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--source", "tasks", "--timeclock", path, DAY],
        gap_client(),
    )
    assert code == 1
    assert "--timeclock needs the afk source" in err


def test_an_unclosed_entry_is_reported_with_the_file_name(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "bad.timeclock", "i 2026-08-30 10:00:00  Climb\n")
    out, code, err = run_cli(
        monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], gap_client()
    )
    assert code == 1
    assert out == ""
    assert "bad.timeclock" in err and "unclosed 'i' entry" in err


def test_a_missing_timeclock_file_is_an_error(monkeypatch, capsys, tmp_path):
    out, code, err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", str(tmp_path / "nope"), DAY],
        gap_client(),
    )
    assert code == 1
    assert "cannot read" in err


def override_client():
    """AFK: active 09-10, AFK 10-11, active 11-12, gap 12-13, active 13-14.

    A task runs 10:30-11:30.
    """
    return FakeActivityWatchClient(
        {
            AFK: [
                make_event(_utc(9), 60, {"status": "not-afk"}),
                make_event(_utc(10), 60, {"status": "afk"}),
                make_event(_utc(11), 60, {"status": "not-afk"}),
                make_event(_utc(13), 60, {"status": "not-afk"}),
            ],
            TASKS: [
                make_event(
                    _utc(10, 30),
                    60,
                    {"project": "Office", "task": "Review", "title": "Office > Review"},
                )
            ],
        }
    )


OVERRIDE = "i 2026-08-30 10:00:00  Climb:Higuera  Visit\no 2026-08-30 11:00:00\n"


def test_the_file_takes_over_the_task_time_it_covers(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "override.timeclock", OVERRIDE)
    out, code, _err = run_cli(
        monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], override_client()
    )
    assert code == 0
    # the 30 minutes of Review inside the tagged 10:00-11:00 are no longer Review's
    assert re.search(r"Review\s+\|\s+00:30\s+\|\s+1", out)
    assert "Visit" in out and "01:00" in out
    # Tracked + Untracked = Wall Clock: 4 + 1 = 5; the 12-13 gap is the only untracked time
    assert "Tracked: 04:00 | Untracked: 01:00 | Inactive: 01:00" in out
    assert "Wall Clock: 05:00" in out


def test_the_project_filter_hides_rows_and_gives_the_excluded_tag_back(
    monkeypatch, capsys, tmp_path
):
    path = write(tmp_path, "override.timeclock", OVERRIDE)
    out, code, _err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", path, "--project", "Office", DAY],
        override_client(),
    )
    assert code == 0
    assert "Visit" not in out
    assert "Review" in out
    # Office's Review stays tracked; the excluded tagged hour and the gap are untracked and inactive
    assert "Tracked: 03:00 | Untracked: 02:00 | Inactive: 02:00" in out
