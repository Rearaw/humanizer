"""Tests for the pause/stop handling around words and new lines."""

import random

import pytest

from pytyper import config, controller
from pytyper import typer as typer_module
from pytyper.ergonomics import Ergonomics
from pytyper.typer import Typer


@pytest.fixture(autouse=True)
def clean_controller():
    controller._stopped.clear()
    controller._paused.clear()
    snapshot = dict(vars(config.cfg))
    config.cfg.VERIFY_TYPED_LINES = False
    config.cfg.DRUNKEN_ENABLED = False
    config.cfg.THINK_EVERY_MIN_WORDS = 100
    config.cfg.THINK_EVERY_MAX_WORDS = 200
    config.cfg.ERGONOMICS_ENABLED = True
    config.cfg.ERGONOMICS_AUTO_DETECT_LAYOUT = False
    config.cfg.KEYBOARD_LAYOUT = "qwerty"
    config.cfg.WORD_SPEED_VARIATION_PERCENT = 0
    config.cfg.REPEAT_WORD_BONUS_PERCENT = 0
    config.cfg.FATIGUE_PERCENT_PER_1000_WORDS = 0
    yield
    controller._stopped.clear()
    controller._paused.clear()
    for key, value in snapshot.items():
        setattr(config.cfg, key, value)


def fake_typer(monkeypatch):
    pressed = []
    monkeypatch.setattr(typer_module.interception, "key_down",
                        lambda key, delay=0: pressed.append(key), raising=False)
    monkeypatch.setattr(typer_module.interception, "key_up",
                        lambda key, delay=0: None, raising=False)
    return Typer(), pressed


def test_newline_waits_for_the_configured_delay(monkeypatch):
    config.cfg.NEWLINE_DELAY_MS = 50
    typist, pressed = fake_typer(monkeypatch)
    sleeps = []
    monkeypatch.setattr(typist, "_sleep_ms", lambda delay: sleeps.append(delay) or True)

    typist.type_unit("a\nb")

    assert "\n" in pressed
    assert 50 in sleeps


def test_stopping_during_a_word_does_not_press_the_following_space(monkeypatch):
    typist, pressed = fake_typer(monkeypatch)

    def stop_mid_word(word):
        pressed.append("WORD:" + word)
        controller.stop()

    monkeypatch.setattr(typist, "_type_word", stop_mid_word)
    typist.type_unit("hello world")

    assert pressed == ["WORD:hello"]


def test_sleep_returns_immediately_when_stopped(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    controller.stop()
    assert typist._sleep_ms(5000) is False


def test_last_key_tracks_typed_characters(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    typist.type_unit("ab")
    assert typist._last_key == "b"


def test_character_delay_uses_the_previous_key(monkeypatch):
    first = Typer(ergonomics=Ergonomics(layout="qwerty", rng=random.Random(9)))
    second = Typer(ergonomics=Ergonomics(layout="qwerty", rng=random.Random(9)))
    first._last_key = "a"
    second._last_key = "a"
    assert first._char_delay("9", 1, 1) > second._char_delay("i", 1, 1)


def test_typing_applies_the_delay_before_the_reached_key(monkeypatch):
    def typed_delays(text):
        typist = Typer(ergonomics=Ergonomics(layout="qwerty", rng=random.Random(4)))
        calls = []
        typist._press = lambda key, delay_ms=0: calls.append((key, delay_ms))
        typist.type_unit(text)
        return calls

    far = typed_delays("a9")
    near = typed_delays("ai")
    assert far[1][0] == "9" and near[1][0] == "i"
    assert far[1][1] > near[1][1]


def test_unsupported_characters_are_skipped_not_pressed(monkeypatch):
    typist, pressed = fake_typer(monkeypatch)
    typist.type_unit("a\u00e9b \U0001F600")
    assert pressed == ["a", "b", " "]
    assert typist.skips == 2
    assert typist.last_skip == "\U0001F600"
    assert typist.words == 1


def test_unknown_key_from_the_driver_is_counted(monkeypatch):
    def unknown(key, delay=0):
        from interception.exceptions import UnknownKeyError
        raise UnknownKeyError(key)

    monkeypatch.setattr(typer_module.interception, "key_down", unknown, raising=False)
    monkeypatch.setattr(typer_module.interception, "key_up",
                        lambda key, delay=0: None, raising=False)
    typist = Typer()
    assert typist._press("\u00e9", 0) is False
    assert typist.skips == 1
    assert typist.last_skip == "\u00e9"


def test_new_line_replaces_editor_auto_indent(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    selected = []
    monkeypatch.setattr(typist, "_select_current_line",
                        lambda: selected.append("select"))
    monkeypatch.setattr(typist, "_sleep_ms", lambda delay: True)

    typist.type_unit("if x:\n    y")

    assert selected == ["select"]


def test_line_start_carries_across_units(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    selected = []
    monkeypatch.setattr(typist, "_select_current_line",
                        lambda: selected.append("select"))
    monkeypatch.setattr(typist, "_sleep_ms", lambda delay: True)

    typist.type_unit("if x:\n")
    assert selected == []
    typist.type_unit("    y")
    assert selected == ["select"]


def test_new_line_selection_happens_before_the_first_key(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    calls = []
    monkeypatch.setattr(typist, "_select_current_line",
                        lambda: calls.append("select"))
    monkeypatch.setattr(typist, "_press",
                        lambda key, delay_ms=0: calls.append(key))
    monkeypatch.setattr(typist, "_sleep_ms", lambda delay: True)

    typist.type_unit("a\nb")

    assert calls == ["a", "\n", "select", "b"]


def test_flush_deletes_auto_indent_only_when_the_line_has_content(monkeypatch):
    typist, _ = fake_typer(monkeypatch)
    typist.verify_lines = True
    monkeypatch.setattr(typist, "_guard_ok", lambda: True)
    pressed = []
    monkeypatch.setattr(typist, "_press",
                        lambda key, delay_ms=0: pressed.append(key))

    typist._copy_line = lambda: "    "
    typist.flush()
    assert pressed[-1] == "delete"

    pressed.clear()
    typist._copy_line = lambda: ""
    typist.flush()
    assert pressed[-1] == "end"
