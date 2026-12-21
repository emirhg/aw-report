"""--productivity: the classification needs the categories file and window data, or it fails."""

from pathlib import Path

from tests.characterization.test_cli_golden import (  # noqa: F401  (autouse fixture re-exported)
    CATEGORIES,
    DAY,
    deterministic_environment,
    run_cli,
    scenario_buckets,
)
from tests.support.fake_aw import FakeActivityWatchClient


def test_productivity_fails_when_the_categories_file_is_missing(monkeypatch, capsys):
    client = FakeActivityWatchClient(scenario_buckets())
    missing = str(Path("/nonexistent/categories.json"))
    out, code, err = run_cli(
        monkeypatch, capsys, ["--productivity", "--categories", missing, DAY], client
    )
    assert code == 1
    assert "--productivity needs the categories file, not found at" in err
    assert out == ""


def test_productivity_fails_without_the_window_source(monkeypatch, capsys):
    client = FakeActivityWatchClient(scenario_buckets())
    out, code, err = run_cli(
        monkeypatch,
        capsys,
        ["--productivity", "--source", "tasks,afk", "--categories", str(CATEGORIES), DAY],
        client,
    )
    assert code == 1
    assert "--productivity need the window source" in err


def test_productivity_fails_in_the_timesheet(monkeypatch, capsys):
    client = FakeActivityWatchClient(scenario_buckets())
    out, code, err = run_cli(
        monkeypatch,
        capsys,
        ["--productivity", "--format", "timesheet", "--categories", str(CATEGORIES), DAY],
        client,
    )
    assert code == 1
    assert "does not apply to --format timesheet" in err


def test_productivity_fails_when_the_period_has_no_window_events(monkeypatch, capsys):
    buckets = scenario_buckets()
    buckets = {name: events for name, events in buckets.items() if "window" not in name}
    client = FakeActivityWatchClient(buckets)
    out, code, err = run_cli(
        monkeypatch, capsys, ["--productivity", "--categories", str(CATEGORIES), DAY], client
    )
    assert code == 1
    assert "found no window events in the period" in err
    assert out == ""
