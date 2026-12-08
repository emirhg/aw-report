"""Characterization tests for `aw-report --format timesheet --timeclock FILE`.

The fake ActivityWatch has an untracked gap 10:00-13:00 (UTC) on DAY, and the timeclock file tags
it. The timesheet shows that time as Billable and as a task row.
"""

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


def _utc(hour: int) -> datetime:
    return datetime(2026, 8, 30, hour, tzinfo=UTC)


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


def test_the_tagged_gap_is_billable_for_the_day_and_in_the_totals(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", path, DAY],
        gap_client(),
    )
    assert code == 0
    # the tagged time leaves Untracked: it is counted once, as Billable
    assert "Untracked: 00:00 | Billable:  03:00" in out  # the period line, aligned
    assert "Untracked: 00:00" in out and "Billable: 03:00" in out  # the grand totals
    assert "Tracked: 02:00 | Untracked: 00:00 | Billable: 03:00" in out
    assert "Site visit" in out and "Climb.Higuera" in out


def test_the_default_sources_include_afk_when_a_timeclock_is_given(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    client = gap_client()
    run_cli(monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], client)
    assert {call["bucket_id"] for call in client.calls} == {AFK, TASKS}


def test_without_a_timeclock_there_is_no_billable_line(monkeypatch, capsys):
    out, code, _err = run_cli(monkeypatch, capsys, ["--format", "timesheet", DAY], gap_client())
    assert code == 0
    assert "Billable" not in out


def test_entries_outside_the_untracked_time_are_not_billable(monkeypatch, capsys, tmp_path):
    text = TAGGED + ("i 2026-08-30 09:10:00  Other  Inside tracked time\no 2026-08-30 09:20:00\n")
    path = write(tmp_path, "tag.timeclock", text)
    out, code, _err = run_cli(
        monkeypatch, capsys, ["--format", "timesheet", "--timeclock", path, DAY], gap_client()
    )
    assert code == 0
    assert "Billable: 03:00" in out
    assert "Inside tracked time" not in out


def test_the_project_filter_applies_to_the_tagged_time(monkeypatch, capsys, tmp_path):
    path = write(tmp_path, "tag.timeclock", TAGGED)
    out, code, _err = run_cli(
        monkeypatch,
        capsys,
        ["--format", "timesheet", "--timeclock", path, "--project", "Office", DAY],
        gap_client(),
    )
    assert code == 0
    assert "Billable: 00:00" in out
    assert "Site visit" not in out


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
