"""The curses screen with a fake window, and the terminal session on a real pseudo-terminal."""

import os
from types import SimpleNamespace

import pytest

from aw_report.timeclock.keys import Key
from aw_report.timeclock.screen import CursesScreen, curses_session, key_codes


class FakeWindow:
    def __init__(self, keys=()):
        self.keys = list(keys)
        self.drawn = []
        self.cursor = None
        self.keypad_flag = None

    def getmaxyx(self):
        return (6, 20)

    def keypad(self, flag):
        self.keypad_flag = flag

    def erase(self):
        self.drawn = []

    def addnstr(self, y, x, text, n):
        self.drawn.append((y, x, text, n))

    def move(self, y, x):
        self.cursor = (y, x)

    def refresh(self):
        self.refreshed = True

    def get_wch(self):
        return self.keys.pop(0)


def fake_curses(window=None):
    """A stand-in for the curses module: the named key codes, and the session calls."""
    calls = []
    window = window or FakeWindow()

    module = SimpleNamespace(
        KEY_UP=259,
        KEY_BTAB=353,
        KEY_DOWN=258,
        KEY_LEFT=260,
        KEY_RIGHT=261,
        KEY_HOME=262,
        KEY_END=360,
        KEY_BACKSPACE=263,
        KEY_DC=330,
        KEY_ENTER=343,
        initscr=lambda: calls.append("initscr") or window,
        raw=lambda: calls.append("raw"),
        noecho=lambda: calls.append("noecho"),
        endwin=lambda: calls.append("endwin"),
    )
    return module, calls, window


def test_key_codes_map_only_the_named_keys_this_build_has():
    module = SimpleNamespace(KEY_UP=259, KEY_BTAB="not a code")
    assert key_codes(module) == {259: Key.UP}


def test_the_screen_reports_its_size_and_draws_the_lines_inside_it():
    window = FakeWindow()
    screen = CursesScreen(window, fake_curses()[0])
    assert screen.size() == (6, 20)
    screen.draw(["one", "two", "three", "four", "five", "six"], (1, 2))
    assert [text for _, _, text, _ in window.drawn] == ["one", "two", "three", "four", "five"]
    assert all(n == 19 for _, _, _, n in window.drawn)  # the last column stays free
    assert window.cursor == (1, 2)
    assert window.refreshed is True


def test_a_cursor_outside_the_window_is_not_moved():
    window = FakeWindow()
    CursesScreen(window, fake_curses()[0]).draw(["x"], (40, 40))
    assert window.cursor is None


def test_read_returns_the_next_decoded_key_and_skips_ignored_ones():
    window = FakeWindow(keys=["\x01", 259, "a"])
    screen = CursesScreen(window, fake_curses()[0])
    assert screen.read() is Key.UP
    assert screen.read() == "a"
    assert window.keys == []


def test_a_session_gives_a_screen_and_redirects_the_terminal_then_restores_it():
    master, slave = os.openpty()
    name = os.ttyname(slave)
    module, calls, window = fake_curses()
    before = os.fstat(1)
    try:
        with curses_session(tty_path=name, curses_module=module) as screen:
            assert isinstance(screen, CursesScreen)
            assert os.ttyname(1) == name  # stdout is the terminal inside the session
            assert os.ttyname(0) == name
        assert window.keypad_flag is True
        assert calls == ["initscr", "raw", "noecho", "endwin"]
        assert os.path.samestat(before, os.fstat(1))  # stdout is restored
    finally:
        os.close(master)
        os.close(slave)


def test_the_terminal_is_restored_and_closed_even_when_the_editor_fails():
    master, slave = os.openpty()
    name = os.ttyname(slave)
    module, calls, _window = fake_curses()
    before = os.fstat(0)
    try:
        with (
            pytest.raises(RuntimeError, match="boom"),
            curses_session(tty_path=name, curses_module=module),
        ):
            raise RuntimeError("boom")
        assert calls[-1] == "endwin"
        assert os.path.samestat(before, os.fstat(0))
    finally:
        os.close(master)
        os.close(slave)


def test_a_missing_terminal_is_an_error_before_anything_changes():
    with pytest.raises(OSError), curses_session(tty_path="/nonexistent/tty-for-tests"):
        pass
