"""The interactive editor: pure state and key handling, plus the drawing of one frame.

Nothing here touches a terminal. ``run_editor`` reads keys from a Screen object, so tests pass a
fake screen with scripted keys (see tests/unit/timeclock/test_editor.py).

Keys: Tab / Enter next field, Shift-Tab previous field, Up / Down other untracked slot, Left /
Right / Home / End move the cursor, Backspace / Delete edit, Ctrl-S save, Esc twice discard,
Ctrl-C abort. Locked rows are skipped by navigation and cannot be edited.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from typing import Protocol

from aw_report.timeclock.keys import Key, KeyEvent
from aw_report.timeclock.model import Row
from aw_report.timeclock.tagging import row_problem

ACCOUNT, DESCRIPTION = 0, 1
ACCOUNT_WIDTH = 28  # the account column; longer accounts push the description right
FIELD_SEPARATOR = " | "
HELP = "Tab/Shift-Tab field  Up/Down slot  Ctrl-S save  Esc Esc discard  Ctrl-C abort"
LEGEND = "# tagged  . untagged  ~ locked  ^ current"


class Outcome(Enum):
    CONTINUE = "continue"
    SAVE = "save"
    DISCARD = "discard"
    ABORT = "abort"


class Screen(Protocol):
    """What the editor needs from a terminal: its size, a frame to draw, and the next key."""

    def size(self) -> tuple[int, int]:
        """(height, width) in character cells."""
        ...

    def draw(self, lines: list[str], cursor: tuple[int, int]) -> None:
        """Show ``lines`` and put the cursor at (row, column)."""
        ...

    def read(self) -> KeyEvent:
        """The next key event, waiting for it if needed."""
        ...


@dataclass
class EditorState:
    rows: list[Row]
    index: int = 0
    field: int = ACCOUNT
    cursor: int = 0
    message: str = ""
    discarding: bool = False

    def current(self) -> Row:
        return self.rows[self.index]

    def text(self) -> str:
        row = self.current()
        return row.account if self.field == ACCOUNT else row.description


def editable_indexes(rows: list[Row]) -> list[int]:
    """Indexes of the rows that can be edited (not locked)."""
    return [i for i, row in enumerate(rows) if not row.locked]


def new_state(rows: list[Row]) -> EditorState:
    """A state on the first editable row (or the first row when every row is locked)."""
    editable = editable_indexes(rows)
    return EditorState(rows=rows, index=editable[0] if editable else 0)


def _set_position(state: EditorState, index: int, field: int) -> None:
    state.index = index
    state.field = field
    state.cursor = len(state.text())


def _move_field(state: EditorState, step: int) -> None:
    """Step through the editable fields, account then description, across the rows."""
    order = [(i, f) for i in editable_indexes(state.rows) for f in (ACCOUNT, DESCRIPTION)]
    if not order:
        state.message = "every untracked slot is locked"
        return
    position = order.index((state.index, state.field)) if (state.index, state.field) in order else 0
    _set_position(state, *order[(position + step) % len(order)])


def _move_row(state: EditorState, step: int) -> None:
    """Move to the next (or previous) editable row, keeping the field."""
    editable = editable_indexes(state.rows)
    later = [i for i in editable if (i > state.index if step > 0 else i < state.index)]
    if not later:
        state.message = "no more untracked slots that way"
        return
    target = min(later) if step > 0 else max(later)
    _set_position(state, target, state.field)


def _edit(state: EditorState, edit: Callable[[str, int], tuple[str, int]]) -> None:
    """Apply ``edit(text, cursor) -> (text, cursor)`` to the current field, unless it is locked."""
    row = state.current()
    if row.locked:
        state.message = "this slot is locked: it is partly covered by an entry; edit the file"
        return
    text, cursor = edit(state.text(), state.cursor)
    if state.field == ACCOUNT:
        row.account = text
    else:
        row.description = text
    state.cursor = cursor


def _insert(text: str, cursor: int, char: str) -> tuple[str, int]:
    return text[:cursor] + char + text[cursor:], cursor + 1


def _delete_before(text: str, cursor: int) -> tuple[str, int]:
    if cursor == 0:
        return text, 0
    return text[: cursor - 1] + text[cursor:], cursor - 1


def _delete_at(text: str, cursor: int) -> tuple[str, int]:
    return text[:cursor] + text[cursor + 1 :], cursor


def _save(state: EditorState) -> Outcome:
    for index, row in enumerate(state.rows):
        problem = row_problem(row)
        if problem is not None:
            state.index = index
            state.field = ACCOUNT if not row.account else DESCRIPTION
            state.cursor = len(state.text())
            state.message = f"{row.start:%H:%M:%S}-{row.end:%H:%M:%S}: {problem}"
            return Outcome.CONTINUE
    return Outcome.SAVE


def handle_key(state: EditorState, key: KeyEvent) -> Outcome:
    """Apply one key to the state and say what the editor does next."""
    if key is Key.ESC:
        if state.discarding:
            return Outcome.DISCARD
        state.discarding = True
        state.message = "press Esc again to discard the changes, or Ctrl-S to save"
        return Outcome.CONTINUE
    state.discarding = False
    state.message = ""
    if key is Key.ABORT:
        return Outcome.ABORT
    if key is Key.SAVE:
        return _save(state)
    if key in (Key.TAB, Key.ENTER):
        _move_field(state, 1)
    elif key is Key.BACKTAB:
        _move_field(state, -1)
    elif key is Key.UP:
        _move_row(state, -1)
    elif key is Key.DOWN:
        _move_row(state, 1)
    elif key is Key.LEFT:
        state.cursor = max(0, state.cursor - 1)
    elif key is Key.RIGHT:
        state.cursor = min(len(state.text()), state.cursor + 1)
    elif key is Key.HOME:
        state.cursor = 0
    elif key is Key.END:
        state.cursor = len(state.text())
    elif key is Key.BACKSPACE:
        _edit(state, _delete_before)
    elif key is Key.DELETE:
        _edit(state, _delete_at)
    else:  # every special Key is handled above, so this is a typed character
        _edit(state, lambda text, cursor: _insert(text, cursor, str(key)))
    return Outcome.CONTINUE


def run_editor(rows: list[Row], screen: Screen) -> list[Row] | None:
    """Edit ``rows`` until saved (the edited rows) or discarded (None).

    Ctrl-C raises KeyboardInterrupt, so the caller can tell an abort from a discard.
    """
    state = new_state(rows)
    while True:
        height, width = screen.size()
        frame = render(state, height, width)
        screen.draw(frame.lines, frame.cursor)
        outcome = handle_key(state, screen.read())
        if outcome is Outcome.SAVE:
            return state.rows
        if outcome is Outcome.DISCARD:
            return None
        if outcome is Outcome.ABORT:
            raise KeyboardInterrupt


@dataclass(frozen=True)
class Frame:
    lines: list[str]
    cursor: tuple[int, int]


def _hms(duration: timedelta) -> str:
    total = round(duration.total_seconds())
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"


def _fit(text: str, width: int) -> str:
    return text[:width]


def _bar(state: EditorState, width: int) -> str:
    """One character per slice of the day's span: # tagged, . untagged, ~ locked, ^ current."""
    cells = max(1, width - 2)
    if not state.rows:
        return "[" + " " * cells + "]"
    first = min(row.start for row in state.rows)
    last = max(row.end for row in state.rows)
    span = (last - first).total_seconds()
    out = []
    for cell in range(cells):
        moment = first + timedelta(seconds=span * (cell + 0.5) / cells)
        char = " "
        for index, row in enumerate(state.rows):
            if row.start <= moment < row.end:
                if index == state.index:
                    char = "^"
                elif row.locked:
                    char = "~"
                elif row.entry() is not None:
                    char = "#"
                else:
                    char = "."
                break
        out.append(char)
    return "[" + "".join(out) + "]"


def _row_block(row: Row, current: bool, width: int) -> tuple[list[str], int, int]:
    """The lines of one row: the row line, then 'was:' for a changed or removed row.

    Returns (lines, account column, description column) of the row line.
    """
    marker = ">" if current else " "
    prefix = (
        f"{marker} {row.start:%H:%M:%S}-{row.end:%H:%M:%S}  {_hms(row.end - row.start)}  "
        f"[{row.status:<9}] "
    )
    account_column = len(prefix)
    description_column = account_column + ACCOUNT_WIDTH + len(FIELD_SEPARATOR)
    if row.locked:
        body = "(partly covered by an entry: edit the file)"
    else:
        body = f"{row.account:<{ACCOUNT_WIDTH}}{FIELD_SEPARATOR}{row.description}"
    lines = [_fit(prefix + body, width)]
    if row.original is not None and row.status in ("changed", "removed"):
        was = f"was: {row.original.account}{FIELD_SEPARATOR}{row.original.description}"
        lines.append(_fit(" " * account_column + was, width))
    return lines, account_column, description_column


def render(state: EditorState, height: int, width: int) -> Frame:
    """One frame: header, timeline bar, the rows around the current one, message and help."""
    width = max(width, 20)
    area = max(1, height - 6)  # header (3), a blank line and the footer (2) take the rest
    tagged = sum(1 for row in state.rows if row.entry() is not None)
    header = [
        _fit(f"Untracked time: {len(state.rows)} slots, {tagged} tagged", width),
        _fit(_bar(state, width), width),
        _fit(LEGEND, width),
    ]
    body: list[str] = []
    current_line = 0
    cursor_column = 0
    for index, row in enumerate(state.rows):
        is_current = index == state.index
        lines, account_column, description_column = _row_block(row, is_current, width)
        if is_current:
            current_line = len(body)
            offset = state.cursor + (
                account_column if state.field == ACCOUNT else description_column
            )
            cursor_column = min(offset, width - 1)
        body.extend(lines)
    if not state.rows:
        body = ["(no untracked time in this period)"]
    top = min(max(0, current_line - area // 2), max(0, len(body) - area))
    visible = body[top : top + area]
    visible += [""] * (area - len(visible))
    lines = [*header, "", *visible, _fit(state.message, width), _fit(HELP, width)]
    cursor_row = len(header) + 1 + (current_line - top)
    return Frame(lines=lines, cursor=(cursor_row, cursor_column))
