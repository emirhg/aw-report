"""Key events of the editor. Tests script them; the curses screen decodes real keys into them."""

from collections.abc import Mapping
from enum import Enum


class Key(Enum):
    TAB = "tab"
    BACKTAB = "backtab"  # Shift-Tab
    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    HOME = "home"
    END = "end"
    ENTER = "enter"
    ESC = "esc"
    BACKSPACE = "backspace"
    DELETE = "delete"
    SAVE = "save"  # Ctrl-S
    ABORT = "abort"  # Ctrl-C


# A key event is a special key, or one printable character typed as text.
KeyEvent = Key | str

_TEXT_KEYS = {
    "\t": Key.TAB,
    "\n": Key.ENTER,
    "\r": Key.ENTER,
    "\x1b": Key.ESC,
    "\x7f": Key.BACKSPACE,
    "\b": Key.BACKSPACE,
    "\x13": Key.SAVE,
    "\x03": Key.ABORT,
}


def decode_text(text: str) -> KeyEvent | None:
    """A character as a key event: a special key, the character itself, or None to ignore it."""
    if text in _TEXT_KEYS:
        return _TEXT_KEYS[text]
    if len(text) == 1 and text.isprintable():
        return text
    return None


def decode(value: str | int, codes: Mapping[int, Key]) -> KeyEvent | None:
    """A value from curses ``get_wch``: a character (str) or a special key code (int)."""
    if isinstance(value, int):
        return codes.get(value)
    return decode_text(value)
