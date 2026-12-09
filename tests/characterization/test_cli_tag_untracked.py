"""Characterization tests for aw-tag-untracked: the editor is driven by scripted keys, the
ActivityWatch data is the in-memory fake, and the terminal is replaced by a scripted screen."""

from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from aw_report.cli.tag_untracked import main
from aw_report.timeclock import Key
from tests.characterization.test_cli_golden import (  # noqa: F401  (autouse fixture re-exported)
    DAY,
    HOST,
    deterministic_environment,
)
from tests.support.fake_aw import FakeActivityWatchClient, make_event

AFK = f"aw-watcher-afk_{HOST}"
TASKS = f"aw-watcher-taskwarrior_{HOST}"
GAP_START = "2026-08-30 10:00:00"
GAP_END = "2026-08-30 13:00:00"


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 8, 30, hour, minute, tzinfo=UTC)


def gap_day() -> dict:
    """Active 09:00-10:00 and 13:00-14:00 with nothing in between: 10:00-13:00 is untracked."""
    return {
        AFK: [
            make_event(_utc(9), 60, {"status": "not-afk"}),
            make_event(_utc(13), 60, {"status": "not-afk"}),
        ],
        TASKS: [],
    }


class ScriptedScreen:
    def __init__(self, keys):
        self.keys = list(keys)

    def size(self):
        return (24, 100)

    def draw(self, lines, cursor):
        pass

    def read(self):
        if not self.keys:
            raise AssertionError("the script ran out of keys")
        return self.keys.pop(0)


def typed(text):
    return list(text)


def session(keys):
    return lambda: nullcontext(ScriptedScreen(keys))


def run(monkeypatch, capsys, argv, buckets, keys=(), factory=None):
    """Run the tool with the fake client; returns (stdout, stderr, exit code, client)."""
    import aw_report.core.aw_http as aw_http

    client = FakeActivityWatchClient(buckets)
    monkeypatch.setattr(aw_http, "ActivityWatchClient", lambda *a, **k: client)
    code = main([*argv], session_factory=factory or session(keys))
    captured = capsys.readouterr()
    return captured.out, captured.err, code, client


@pytest.fixture(autouse=True)
def private_lock_dir(monkeypatch, tmp_path):
    """The single-instance lock lives under the cache dir: never share it with a real run."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


TAG_ONE = [*typed("Climb:Higuera"), Key.TAB, *typed("Site visit"), Key.SAVE]


def test_a_tagged_gap_is_written_to_stdout_as_a_timeclock_pair(monkeypatch, capsys):
    out, err, code, _client = run(monkeypatch, capsys, [DAY], gap_day(), keys=TAG_ONE)
    assert code == 0
    assert err == ""
    assert out == (f"i {GAP_START}  Climb:Higuera  Site visit\no {GAP_END}\n")


def test_only_the_afk_bucket_is_read(monkeypatch, capsys):
    """Inactive time comes from the AFK bucket alone: taskwarrior does not change the offer."""
    _out, _err, _code, client = run(monkeypatch, capsys, [DAY], gap_day(), keys=TAG_ONE)
    assert {call["bucket_id"] for call in client.calls} == {AFK}


def test_out_writes_the_file_and_stdout_stays_empty(monkeypatch, capsys, tmp_path):
    target = tmp_path / "out.timeclock"
    out, _err, code, _client = run(
        monkeypatch, capsys, [DAY, "--out", str(target)], gap_day(), keys=TAG_ONE
    )
    assert code == 0
    assert out == ""
    assert target.read_text(encoding="utf-8") == (
        f"i {GAP_START}  Climb:Higuera  Site visit\no {GAP_END}\n"
    )


def test_in_keeps_the_other_entries_and_shows_the_previous_value(monkeypatch, capsys, tmp_path):
    existing = tmp_path / "in.timeclock"
    existing.write_text(
        f"i {GAP_START}  Old  Note\no {GAP_END}\n"
        "i 2026-08-30 15:00:00  Other\no 2026-08-30 16:00:00\n",
        encoding="utf-8",
    )
    keys = [Key.END, *[Key.BACKSPACE] * 3, *typed("New"), Key.SAVE]
    out, _err, code, _client = run(
        monkeypatch, capsys, [DAY, "--in", str(existing)], gap_day(), keys=keys
    )
    assert code == 0
    assert out == (
        f"i {GAP_START}  New  Note\n"
        f"o {GAP_END}\n"
        "i 2026-08-30 15:00:00  Other\n"
        "o 2026-08-30 16:00:00\n"
    )


def test_in_and_out_may_be_the_same_file(monkeypatch, capsys, tmp_path):
    existing = tmp_path / "same.timeclock"
    existing.write_text(f"i {GAP_START}  Old\no {GAP_END}\n", encoding="utf-8")
    keys = [Key.END, *[Key.BACKSPACE] * 3, *typed("New"), Key.SAVE]
    _out, _err, code, _client = run(
        monkeypatch,
        capsys,
        [DAY, "--in", str(existing), "--out", str(existing)],
        gap_day(),
        keys=keys,
    )
    assert code == 0
    assert existing.read_text(encoding="utf-8") == f"i {GAP_START}  New\no {GAP_END}\n"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".aw-tag-")]


def test_clearing_a_tagged_slot_removes_its_entry(monkeypatch, capsys, tmp_path):
    existing = tmp_path / "remove.timeclock"
    existing.write_text(f"i {GAP_START}  Old\no {GAP_END}\n", encoding="utf-8")
    keys = [Key.END, *[Key.BACKSPACE] * 3, Key.SAVE]
    out, _err, code, _client = run(
        monkeypatch, capsys, [DAY, "--in", str(existing)], gap_day(), keys=keys
    )
    assert code == 0
    assert out == ""


def test_an_unclosed_entry_in_the_input_is_rejected(monkeypatch, capsys, tmp_path):
    existing = tmp_path / "bad.timeclock"
    existing.write_text(f"i {GAP_START}  Old\n", encoding="utf-8")
    out, err, code, _client = run(monkeypatch, capsys, [DAY, "--in", str(existing)], gap_day())
    assert code == 1
    assert out == ""
    assert "unclosed 'i' entry" in err


def test_a_missing_input_file_is_an_error(monkeypatch, capsys, tmp_path):
    out, err, code, _client = run(
        monkeypatch, capsys, [DAY, "--in", str(tmp_path / "missing")], gap_day()
    )
    assert code == 1
    assert "cannot read" in err


def test_no_untracked_time_writes_nothing_and_says_so(monkeypatch, capsys):
    buckets = {
        AFK: [make_event(_utc(9), 300, {"status": "not-afk"})],
        TASKS: [],
    }
    out, err, code, _client = run(monkeypatch, capsys, [DAY], buckets, keys=[])
    assert code == 0
    assert out == ""
    assert "nothing to tag" in err


def test_discarding_writes_nothing_and_fails(monkeypatch, capsys):
    out, err, code, _client = run(monkeypatch, capsys, [DAY], gap_day(), keys=[Key.ESC, Key.ESC])
    assert code == 1
    assert out == ""
    assert "Discarded" in err


def test_ctrl_c_aborts_with_status_130(monkeypatch, capsys):
    out, err, code, _client = run(monkeypatch, capsys, [DAY], gap_day(), keys=[Key.ABORT])
    assert code == 130
    assert out == ""
    assert "Aborted" in err


def test_without_a_terminal_the_editor_cannot_start(monkeypatch, capsys):
    def no_terminal():
        raise OSError(6, "No such device or address")

    out, err, code, _client = run(
        monkeypatch, capsys, [DAY], gap_day(), factory=lambda: no_terminal()
    )
    assert code == 1
    assert out == ""
    assert "needs a terminal" in err


def test_a_bad_period_is_rejected_by_the_period_parser(monkeypatch, capsys):
    # The shared period parser reports the error and exits with status 1 itself (as in aw-report)
    import aw_report.core.aw_http as aw_http

    monkeypatch.setattr(aw_http, "ActivityWatchClient", lambda *a, **k: None)
    with pytest.raises(SystemExit) as caught:
        main(["not-a-period"], session_factory=session([]))
    assert caught.value.code == 1
    assert "Invalid period format" in capsys.readouterr().err


def test_an_unwritable_output_is_an_error(monkeypatch, capsys, tmp_path):
    target = tmp_path / "no-such-dir" / "out.timeclock"
    out, err, code, _client = run(
        monkeypatch, capsys, [DAY, "--out", str(target)], gap_day(), keys=TAG_ONE
    )
    assert code == 1
    assert "cannot write" in err


def test_times_are_local_to_the_configured_timezone(monkeypatch, capsys, tmp_path):
    config_dir = tmp_path / "xdg" / "tw-report"
    config_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        '[activitywatch]\ntimezone = "Asia/Tokyo"\n', encoding="utf-8"
    )
    out, _err, code, _client = run(monkeypatch, capsys, [DAY], gap_day(), keys=TAG_ONE)
    assert code == 0
    # 10:00-13:00 UTC is 19:00-22:00 in Tokyo, and the day is the Tokyo day
    assert out == "i 2026-08-30 19:00:00  Climb:Higuera  Site visit\no 2026-08-30 22:00:00\n"


class RecordingScreen(ScriptedScreen):
    def __init__(self, keys):
        super().__init__(keys)
        self.frames = []

    def draw(self, lines, cursor):
        self.frames.append(lines)


def test_the_editor_shows_local_clock_times(monkeypatch, capsys, tmp_path):
    config_dir = tmp_path / "xdg" / "tw-report"
    config_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        '[activitywatch]\ntimezone = "Asia/Tokyo"\n', encoding="utf-8"
    )
    import aw_report.core.aw_http as aw_http

    screen = RecordingScreen([Key.ESC, Key.ESC])
    monkeypatch.setattr(aw_http, "ActivityWatchClient", lambda *a, **k: gap_day_client())
    assert main([DAY], session_factory=lambda: nullcontext(screen)) == 1
    shown = "\n".join(screen.frames[0])
    assert "19:00:00-22:00:00" in shown  # 10:00-13:00 UTC, shown in Tokyo time
    assert "10:00:00-13:00:00" not in shown


def gap_day_client():
    return FakeActivityWatchClient(gap_day())


def test_the_file_keeps_the_colon_account_and_the_project_is_dotted(monkeypatch, capsys):
    from aw_report.pipeline.untracked import account_to_project

    out, _err, _code, _client = run(monkeypatch, capsys, [DAY], gap_day(), keys=TAG_ONE)
    assert "Climb:Higuera" in out
    assert account_to_project("Climb:Higuera") == "Climb.Higuera"


def test_an_output_naming_a_directory_is_an_error_and_leaves_no_temporary_file(
    monkeypatch, capsys, tmp_path
):
    out, err, code, _client = run(
        monkeypatch, capsys, [DAY, "--out", str(tmp_path)], gap_day(), keys=TAG_ONE
    )
    assert code == 1
    assert "cannot write" in err
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".aw-tag-")]


def test_without_a_session_seam_the_terminal_session_is_used(monkeypatch, capsys):
    import aw_report.core.aw_http as aw_http
    import aw_report.timeclock.screen as screen_module

    scripted = ScriptedScreen(TAG_ONE)
    monkeypatch.setattr(
        aw_http, "ActivityWatchClient", lambda *a, **k: FakeActivityWatchClient(gap_day())
    )
    monkeypatch.setattr(screen_module, "curses_session", lambda: nullcontext(scripted))
    assert main([DAY]) == 0
    assert capsys.readouterr().out.startswith("i 2026-08-30 10:00:00  Climb:Higuera")


def test_a_second_run_while_one_is_running_is_refused(monkeypatch, capsys):
    import aw_report.cli.tag_untracked as module
    from aw_report.core.single_instance import AlreadyRunningError

    class Busy:
        def __enter__(self):
            raise AlreadyRunningError("busy")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(module, "single_instance", lambda name: Busy())
    assert main([DAY], session_factory=session([])) == 1
    assert "already running" in capsys.readouterr().err
