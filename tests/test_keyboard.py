"""Tests for the shared physical keyboard geometry."""

import pytest

from pytyper import keyboard


@pytest.mark.parametrize("layout", keyboard.layout_names())
def test_shifted_rows_line_up_with_unshifted_rows(layout):
    for unshifted, shifted in zip(keyboard.UNSHIFTED[layout], keyboard.SHIFTED[layout]):
        assert len(unshifted[0]) == len(shifted[0]), layout


@pytest.mark.parametrize("layout", keyboard.layout_names())
def test_characters_resolve_to_keys(layout):
    for char in "aqz09AOZ":
        info = keyboard.key_for(char, layout)
        assert info is not None, (layout, char)


def test_uppercase_and_azerty_digits_need_shift():
    assert keyboard.key_for("A", "qwerty").shift is True
    assert keyboard.key_for("1", "qwerty").shift is False
    assert keyboard.key_for("1", "azerty").shift is True


def test_special_keys_are_available():
    assert keyboard.key_for(" ").finger == "thumb"
    assert keyboard.key_for("\n").finger == "pinky"
    assert keyboard.key_for("\t").hand == "L"
    assert keyboard.key_for("\b").hand == "R"


@pytest.mark.parametrize("layout", keyboard.layout_names())
def test_number_row_is_farther_than_a_nearby_letter(layout):
    a = keyboard.key_for("a", layout)
    nine = keyboard.key_for("9", layout)
    i = keyboard.key_for("i", layout)
    assert keyboard.distance(a, nine) > keyboard.distance(a, i)


@pytest.mark.parametrize("layout", keyboard.layout_names())
def test_neighbours_stay_typable_and_same_class(layout):
    mapping = keyboard.neighbours(layout)
    assert mapping
    for char, close in mapping.items():
        assert char.isascii() and char.isalnum()
        for other in close:
            assert other.isascii() and other.isalnum()
            assert other.isdigit() == char.isdigit()
            assert other != char
