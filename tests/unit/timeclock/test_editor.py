"""The editor driven by scripted keys: navigation, typing, validation, discard, and the frame."""

from datetime import UTC, datetime, timedelta

import pytest

from aw_report.timeclock import Entry, Key, Row, build_rows, run_editor
from aw_report.timeclock.editor import (
    ACCOUNT,
    DESCRIPTION,
    EditorState,
    Outcome,
    handle_key,
    new_state,
    render,
)

BASE = datetime(2026, 12, 7, 9, 0, 0, tzinfo=UTC)


def at(hours: float) -> datetime:
    return BASE + timedelta(hours=hours)


def rows_of(*spans: tuple[float, float]) -> list[Row]:
    return [Row(at(start), at(end)) for start, end in spans]


def typed(text: str) -> list[str]:
    return list(text)


class ScriptedScreen:
    """A Screen that replays scripted keys and records what was drawn."""

    def __init__(self, keys, size=(24, 100)):
        self.keys = list(keys)
        self.frames = []
        self._size = size

    def size(self):
        return self._size

    def draw(self, lines, cursor):
        self.frames.append((lines, cursor))

    def read(self):
        if not self.keys:
            raise AssertionError("the script ran out of keys")
        return self.keys.pop(0)


def press(state: EditorState, *keys) -> list[Outcome]:
    return [handle_key(state, key) for key in keys]


# navigation ---------------------------------------------------------------------------------------


def test_tab_moves_account_then_description_then_the_next_row_and_wraps():
    state = new_state(rows_of((0, 1), (2, 3)))
    press(state, Key.TAB)
    assert (state.index, state.field) == (0, DESCRIPTION)
    press(state, Key.TAB)
    assert (state.index, state.field) == (1, ACCOUNT)
    press(state, Key.TAB, Key.TAB)
    assert (state.index, state.field) == (0, ACCOUNT)


def test_shift_tab_and_enter_move_the_other_way_and_forward():
    state = new_state(rows_of((0, 1), (2, 3)))
    press(state, Key.BACKTAB)
    assert (state.index, state.field) == (1, DESCRIPTION)
    press(state, Key.ENTER)
    assert (state.index, state.field) == (0, ACCOUNT)


def test_up_and_down_move_between_slots_and_stop_at_the_ends():
    state = new_state(rows_of((0, 1), (2, 3), (4, 5)))
    press(state, Key.DOWN)
    assert state.index == 1
    press(state, Key.DOWN, Key.DOWN)
    assert state.index == 2
    assert state.message == "no more untracked slots that way"
    press(state, Key.UP)
    assert state.index == 1


def test_locked_slots_are_skipped_by_navigation_and_never_selected_first():
    rows = rows_of((0, 1), (2, 3), (4, 5))
    rows[0].locked = True
    state = new_state(rows)
    assert state.index == 1
    press(state, Key.DOWN)
    assert state.index == 2
    press(state, Key.UP)
    assert state.index == 1


def test_with_only_locked_slots_the_editor_says_so():
    rows = rows_of((0, 1))
    rows[0].locked = True
    state = new_state(rows)
    press(state, Key.TAB)
    assert state.message == "every untracked slot is locked"


def test_an_all_locked_list_starts_on_the_first_row():
    rows = rows_of((0, 1), (2, 3))
    for row in rows:
        row.locked = True
    assert new_state(rows).index == 0


# typing and cursor -------------------------------------------------------------------------------


def test_typing_fills_the_account_and_the_description():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("Climb.Higuera"), Key.TAB, *typed("Site visit"))
    row = state.rows[0]
    assert (row.account, row.description) == ("Climb.Higuera", "Site visit")
    assert row.status == "new"


def test_left_right_home_and_end_move_the_cursor_inside_the_field():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("abc"))
    press(state, Key.LEFT, Key.LEFT)
    assert state.cursor == 1
    press(state, Key.HOME)
    assert state.cursor == 0
    press(state, Key.LEFT)
    assert state.cursor == 0
    press(state, Key.END, Key.RIGHT)
    assert state.cursor == 3
    press(state, *typed("d"))
    assert state.rows[0].account == "abcd"


def test_insert_in_the_middle_and_backspace_and_delete():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("ac"), Key.LEFT, *typed("b"))
    assert state.rows[0].account == "abc"
    press(state, Key.BACKSPACE)
    assert state.rows[0].account == "ac"
    press(state, Key.HOME, Key.DELETE)
    assert state.rows[0].account == "c"


def test_backspace_at_the_start_of_a_field_does_nothing():
    state = new_state(rows_of((0, 1)))
    press(state, Key.BACKSPACE, Key.DELETE)
    assert state.rows[0].account == ""
    assert state.cursor == 0


def test_a_locked_slot_refuses_edits_with_a_message():
    rows = rows_of((0, 1))
    rows[0].locked = True
    state = new_state(rows)
    press(state, *typed("x"), Key.BACKSPACE, Key.DELETE)
    assert state.message == "this slot is locked: it is partly covered by an entry; edit the file"
    assert state.rows[0].account == ""


# validation and status ----------------------------------------------------------------------------


def test_save_refuses_a_description_without_an_account_and_moves_to_that_row():
    state = new_state(rows_of((0, 1), (2, 3)))
    # row 0 stays empty (fine); row 1 gets a description but no account
    press(state, Key.TAB, Key.TAB, Key.TAB, *typed("Visit"))
    outcome = handle_key(state, Key.SAVE)
    assert outcome is Outcome.CONTINUE
    assert state.index == 1
    assert state.message.endswith("a description needs an account")


def test_save_refuses_an_account_with_two_spaces_and_points_at_the_account():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("Climb  Higuera"))
    assert handle_key(state, Key.SAVE) is Outcome.CONTINUE
    assert state.field == DESCRIPTION
    assert "two spaces" in state.message


def test_save_points_at_the_account_field_when_the_account_is_missing():
    state = new_state(rows_of((0, 1)))
    press(state, Key.TAB, *typed("Visit"))
    assert handle_key(state, Key.SAVE) is Outcome.CONTINUE
    assert state.field == ACCOUNT


def test_save_succeeds_with_valid_rows():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("Climb"))
    assert handle_key(state, Key.SAVE) is Outcome.SAVE


def test_an_edited_entry_is_changed_and_its_previous_value_is_shown():
    rows = build_rows(
        [(at(0), at(1))],
        [Entry(at(0), at(1), "Climb", "Visit")],
    )
    state = new_state(rows)
    assert state.rows[0].status == "unchanged"
    press(state, *typed("2"))
    assert state.rows[0].status == "changed"
    frame = render(state, 24, 100)
    assert any("was: Climb | Visit" in line for line in frame.lines)


def test_clearing_the_account_of_a_tagged_row_removes_it():
    rows = build_rows([(at(0), at(1))], [Entry(at(0), at(1), "Climb", "")])
    state = new_state(rows)
    assert state.rows[0].status == "unchanged"
    press(state, Key.END, *[Key.BACKSPACE] * len("Climb"))
    assert state.rows[0].status == "removed"
    assert state.rows[0].entry() is None


# discard and abort --------------------------------------------------------------------------------


def test_esc_twice_discards_and_asks_once_in_between():
    state = new_state(rows_of((0, 1)))
    assert handle_key(state, Key.ESC) is Outcome.CONTINUE
    assert "press Esc again" in state.message
    assert handle_key(state, Key.ESC) is Outcome.DISCARD


def test_any_other_key_cancels_the_pending_discard():
    state = new_state(rows_of((0, 1)))
    press(state, Key.ESC, *typed("x"))
    assert handle_key(state, Key.ESC) is Outcome.CONTINUE


def test_ctrl_c_aborts_at_once():
    assert handle_key(new_state(rows_of((0, 1))), Key.ABORT) is Outcome.ABORT


# run_editor ---------------------------------------------------------------------------------------


def test_run_editor_returns_the_edited_rows_when_saved():
    rows = rows_of((0, 1), (2, 3))
    keys = [*typed("Climb"), Key.TAB, *typed("Visit"), Key.DOWN, Key.SAVE]
    screen = ScriptedScreen(keys)
    result = run_editor(rows, screen)
    assert result is rows
    assert [r.entry() for r in result] == [Entry(at(0), at(1), "Climb", "Visit"), None]
    assert len(screen.frames) == len(keys)  # every key is followed by a redraw


def test_run_editor_returns_none_when_discarded():
    assert run_editor(rows_of((0, 1)), ScriptedScreen([Key.ESC, Key.ESC])) is None


def test_run_editor_raises_keyboard_interrupt_on_ctrl_c():
    with pytest.raises(KeyboardInterrupt):
        run_editor(rows_of((0, 1)), ScriptedScreen([Key.ABORT]))


def test_run_editor_keeps_going_after_a_refused_save():
    rows = rows_of((0, 1))
    keys = [Key.TAB, *typed("Visit"), Key.SAVE, *typed("x"), Key.SAVE]
    result = run_editor(rows, ScriptedScreen(keys))
    assert result is rows
    assert result[0].account == "x"
    assert result[0].description == "Visit"


# frame ------------------------------------------------------------------------------------------


def test_the_frame_has_header_bar_legend_rows_message_and_help():
    frame = render(new_state(rows_of((0, 1), (2, 3))), 24, 60)
    assert frame.lines[0] == "Untracked time: 2 slots, 0 tagged"
    assert frame.lines[1].startswith("[") and frame.lines[1].endswith("]")
    assert frame.lines[2].startswith("# tagged")
    assert frame.lines[-1].startswith("Tab/Shift-Tab")


def test_the_bar_marks_tagged_locked_and_current_slots():
    # slot 0 has an entry (tagged); slot 1 is the current one; slot 2 is partly covered (locked)
    rows = build_rows(
        [(at(0), at(1)), (at(2), at(3)), (at(4), at(5))],
        [Entry(at(0), at(1), "Climb", ""), Entry(at(4.5), at(6), "Other", "")],
    )
    state = new_state(rows)
    state.index = 1
    bar = render(state, 24, 80).lines[1]
    assert "#" in bar  # tagged slot
    assert "^" in bar  # current slot
    assert "~" in bar  # locked slot
    assert "." not in bar  # no plain untagged slot left


def test_the_bar_shows_untagged_slots_as_dots():
    state = new_state(rows_of((0, 1), (2, 3)))
    state.index = 1
    bar = render(state, 24, 80).lines[1]
    assert "." in bar and "^" in bar


def test_a_frame_with_no_untracked_time_says_so():
    frame = render(new_state([]), 24, 60)
    assert any("no untracked time" in line for line in frame.lines)
    assert frame.lines[1] == "[" + " " * 58 + "]"


def test_the_cursor_is_on_the_current_field():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("abc"))
    frame = render(state, 24, 100)
    row_line, column = frame.cursor
    assert frame.lines[row_line].startswith(">")
    assert column == frame.lines[row_line].index("abc") + 3


def test_the_cursor_on_the_description_is_after_the_separator():
    state = new_state(rows_of((0, 1)))
    press(state, Key.TAB, *typed("Visit"))
    frame = render(state, 24, 100)
    row_line, column = frame.cursor
    assert frame.lines[row_line][column - 5 : column] == "Visit"


def test_a_narrow_terminal_is_drawn_at_its_width_and_the_cursor_stays_inside():
    state = new_state(rows_of((0, 1)))
    press(state, *typed("a" * 40))
    frame = render(state, 24, 30)
    assert all(len(line) <= 30 for line in frame.lines)
    assert frame.cursor[1] < 30


def test_very_small_terminals_still_render_one_slot_at_a_time():
    state = new_state(rows_of((0, 1), (2, 3)))
    frame = render(state, 3, 60)
    assert any(line.startswith(">") for line in frame.lines)


def test_a_long_list_scrolls_to_keep_the_current_slot_visible():
    rows = rows_of(*[(i, i + 0.5) for i in range(30)])
    state = new_state(rows)
    state.index = 25
    frame = render(state, 12, 80)
    assert any(line.startswith(">") for line in frame.lines)
    state.index = 0
    frame = render(state, 12, 80)
    assert frame.lines[frame.cursor[0]].startswith(">")


def test_the_rows_are_padded_to_the_height_when_few_fit():
    frame = render(new_state(rows_of((0, 1))), 40, 80)
    assert len(frame.lines) >= 40 - 1


def test_the_frame_shows_the_entry_status_and_duration_of_each_row():
    rows = rows_of((0, 1.5))
    rows[0].account = "Climb"
    frame = render(new_state(rows), 24, 100)
    row_line = next(line for line in frame.lines if "09:00:00-10:30:00" in line)
    assert "1:30:00" in row_line and "[new" in row_line and "Climb" in row_line


def test_a_removed_row_shows_what_it_was():
    rows = build_rows([(at(0), at(1))], [Entry(at(0), at(1), "Climb", "Visit")])
    rows[0].account = ""
    rows[0].description = ""
    frame = render(new_state(rows), 24, 100)
    assert any("was: Climb | Visit" in line for line in frame.lines)


def test_a_locked_row_is_drawn_with_the_explanation():
    rows = rows_of((0, 1))
    rows[0].locked = True
    frame = render(new_state(rows), 24, 100)
    assert any("partly covered by an entry: edit the file" in line for line in frame.lines)


def test_the_message_line_shows_the_current_message():
    state = new_state(rows_of((0, 1)))
    handle_key(state, Key.ESC)
    assert render(state, 24, 100).lines[-2].startswith("press Esc again")


@pytest.mark.parametrize("width", [1, 5])
def test_very_narrow_widths_are_drawn_at_least_twenty_columns(width):
    frame = render(new_state(rows_of((0, 1))), 24, width)
    assert all(len(line) <= 20 for line in frame.lines)
