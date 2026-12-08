"""The curses screen for the editor, and the session that connects it to the terminal.

``curses_session`` makes the terminal usable even when stdout is a pipe or a file: it points file
descriptors 0 and 1 at ``/dev/tty`` for the session and restores them afterwards, so the result
can be written to stdout once the editor has closed.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType
from typing import Any

from aw_report.timeclock.editor import Screen
from aw_report.timeclock.keys import Key, KeyEvent, decode

# curses key names the editor uses, mapped to the events they produce
_NAMED_KEYS = {
    "KEY_UP": Key.UP,
    "KEY_DOWN": Key.DOWN,
    "KEY_LEFT": Key.LEFT,
    "KEY_RIGHT": Key.RIGHT,
    "KEY_HOME": Key.HOME,
    "KEY_END": Key.END,
    "KEY_BTAB": Key.BACKTAB,
    "KEY_BACKSPACE": Key.BACKSPACE,
    "KEY_DC": Key.DELETE,
    "KEY_ENTER": Key.ENTER,
}


def key_codes(curses_module: ModuleType) -> dict[int, Key]:
    """The integer codes of the named special keys in this curses build."""
    codes: dict[int, Key] = {}
    for name, key in _NAMED_KEYS.items():
        code = getattr(curses_module, name, None)
        if isinstance(code, int):
            codes[code] = key
    return codes


class CursesScreen:
    """The editor's Screen on a curses window. ``window`` and ``curses_module`` are injectable."""

    def __init__(self, window: Any, curses_module: ModuleType) -> None:
        self._window = window
        self._codes = key_codes(curses_module)

    def size(self) -> tuple[int, int]:
        height, width = self._window.getmaxyx()
        return height, width

    def draw(self, lines: list[str], cursor: tuple[int, int]) -> None:
        height, width = self.size()
        self._window.erase()
        for y, line in enumerate(lines[: max(0, height - 1)]):
            self._window.addnstr(y, 0, line, max(0, width - 1))
        row, column = cursor
        if 0 <= row < height and 0 <= column < width:
            self._window.move(row, column)
        self._window.refresh()

    def read(self) -> KeyEvent:
        while True:
            event = decode(self._window.get_wch(), self._codes)
            if event is not None:
                return event


@contextmanager
def curses_session(
    tty_path: str = "/dev/tty", curses_module: ModuleType | None = None
) -> Iterator[Screen]:
    """A Screen on the terminal for the duration of the block; the descriptors are restored after.

    Raises OSError when there is no terminal to open (for example a cron job).
    """
    if curses_module is None:
        import curses  # imported only when the editor runs (curses is missing on Windows)

        curses_module = curses
    tty = os.open(tty_path, os.O_RDWR)
    saved_stdin, saved_stdout = os.dup(0), os.dup(1)
    try:
        os.dup2(tty, 0)
        os.dup2(tty, 1)
        window = curses_module.initscr()
        try:
            curses_module.raw()  # Ctrl-C and Ctrl-S arrive as keys
            curses_module.noecho()
            window.keypad(True)
            yield CursesScreen(window, curses_module)
        finally:
            curses_module.endwin()
    finally:
        os.dup2(saved_stdin, 0)
        os.dup2(saved_stdout, 1)
        os.close(saved_stdin)
        os.close(saved_stdout)
        os.close(tty)
