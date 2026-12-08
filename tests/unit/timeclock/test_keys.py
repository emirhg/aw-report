"""Decoding of key events: characters, control keys and curses codes."""

import pytest

from aw_report.timeclock.keys import Key, decode, decode_text


@pytest.mark.parametrize(
    "text, key",
    [
        ("\t", Key.TAB),
        ("\n", Key.ENTER),
        ("\r", Key.ENTER),
        ("\x1b", Key.ESC),
        ("\x7f", Key.BACKSPACE),
        ("\b", Key.BACKSPACE),
        ("\x13", Key.SAVE),
        ("\x03", Key.ABORT),
    ],
)
def test_control_characters_are_special_keys(text, key):
    assert decode_text(text) is key


def test_a_printable_character_is_typed_as_itself():
    assert decode_text("a") == "a"
    assert decode_text("ñ") == "ñ"


@pytest.mark.parametrize("text", ["\x01", "ab", ""])
def test_other_text_is_ignored(text):
    assert decode_text(text) is None


def test_a_curses_code_is_decoded_through_the_table():
    codes = {259: Key.UP, 353: Key.BACKTAB}
    assert decode(259, codes) is Key.UP
    assert decode(353, codes) is Key.BACKTAB


def test_an_unknown_curses_code_is_ignored():
    assert decode(999, {}) is None


def test_text_from_get_wch_goes_through_the_text_table():
    assert decode("\t", {}) is Key.TAB
    assert decode("x", {}) == "x"
