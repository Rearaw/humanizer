"""Tests for ergonomic inter-key timing and layout detection fallback."""

import random

import pytest

from pytyper import config, ergonomics


@pytest.fixture(autouse=True)
def ergonomic_defaults():
    snapshot = dict(vars(config.cfg))
    config.cfg.ERGONOMICS_ENABLED = True
    config.cfg.ERGONOMICS_AUTO_DETECT_LAYOUT = False
    config.cfg.ERGONOMICS_STRENGTH_PERCENT = 100
    config.cfg.KEYBOARD_LAYOUT = "qwerty"
    config.cfg.KEY_TRAVEL_MS_PER_UNIT = 9
    config.cfg.SAME_FINGER_PENALTY_MS = 20
    config.cfg.SAME_HAND_PENALTY_MS = 6
    config.cfg.ALT_HAND_BONUS_MS = 4
    config.cfg.NUMBER_ROW_PENALTY_MS = 20
    config.cfg.SHIFT_PENALTY_MS = 12
    config.cfg.REPEAT_KEY_BONUS_MS = 14
    config.cfg.REPEAT_WORD_BONUS_PERCENT = 10
    config.cfg.WORD_SPEED_VARIATION_PERCENT = 0
    config.cfg.PUNCTUATION_PAUSE_MS = 35
    config.cfg.FATIGUE_PERCENT_PER_1000_WORDS = 0
    config.cfg.FATIGUE_MAX_PERCENT = 20
    yield
    for key, value in snapshot.items():
        setattr(config.cfg, key, value)


def model():
    return ergonomics.Ergonomics(layout="qwerty", rng=random.Random(3))


def test_number_row_is_slower_than_a_nearby_letter():
    assert model().estimate("a", "9") > model().estimate("a", "i")


def test_repeated_key_is_fastest():
    repeated = model().estimate("a", "a")
    adjacent = model().estimate("a", "s")
    same_finger = model().estimate("e", "d")
    assert repeated < adjacent < same_finger


def test_same_finger_is_slower_than_same_hand_adjacent():
    assert model().estimate("e", "d") > model().estimate("a", "s")


def test_alternating_hands_is_faster_than_same_hand():
    assert model().estimate("t", "h") < model().estimate("a", "s")


def test_shift_adds_delay():
    assert model().estimate("a", "A") > model().estimate("a", "a")


def test_punctuation_adds_a_pause():
    assert model().estimate(".", "a") > model().estimate("i", "a")


def test_strength_scales_pair_cost():
    config.cfg.ERGONOMICS_STRENGTH_PERCENT = 0
    assert ergonomics.pair_cost("a", "9", layout="qwerty") == 0.0
    config.cfg.ERGONOMICS_STRENGTH_PERCENT = 200
    full = ergonomics.pair_cost("a", "9", layout="qwerty")
    config.cfg.ERGONOMICS_STRENGTH_PERCENT = 100
    half = ergonomics.pair_cost("a", "9", layout="qwerty")
    assert full == pytest.approx(half * 2)


def test_zero_strength_does_not_reserve_ergonomic_headroom():
    config.cfg.ERGONOMICS_STRENGTH_PERCENT = 0
    config.cfg.BASE_CHAR_DELAY_MS = 240
    config.cfg.MIN_CHAR_DELAY_MS = 70
    config.cfg.MAX_CHAR_DELAY_MS = 240
    assert model().estimate("a", "i") == 240


def test_narrow_delay_range_still_keeps_ergonomic_order():
    config.cfg.BASE_CHAR_DELAY_MS = 200
    config.cfg.MIN_CHAR_DELAY_MS = 70
    config.cfg.MAX_CHAR_DELAY_MS = 240
    typist = model()
    far = typist.estimate("a", "9")
    near = typist.estimate("a", "i")
    assert far > near
    assert near <= 240 and far <= 240
    assert typist.estimate("a", "a") < near


def test_fatigue_does_not_flatten_a_narrow_delay_range():
    config.cfg.BASE_CHAR_DELAY_MS = 200
    config.cfg.MIN_CHAR_DELAY_MS = 70
    config.cfg.MAX_CHAR_DELAY_MS = 240
    typist = model()
    typist._fatigue = 1.2
    far = typist.estimate("a", "9")
    near = typist.estimate("a", "i")
    assert far > near
    assert far <= 240


def test_disabled_model_returns_none():
    config.cfg.ERGONOMICS_ENABLED = False
    assert model().delay("a", "i") is None


def test_repeated_word_gets_faster():
    config.cfg.REPEAT_WORD_BONUS_PERCENT = 25
    typist = model()
    typist.begin_word("the")
    typist.end_word("the")
    typist.begin_word("the")
    assert typist._word_speed == pytest.approx(0.75)

    other = model()
    other.begin_word("cat")
    other.end_word("cat")
    other.begin_word("dog")
    assert other._word_speed == pytest.approx(1.0)


def test_fatigue_grows_with_words_and_respects_the_cap():
    config.cfg.FATIGUE_PERCENT_PER_1000_WORDS = 10
    config.cfg.FATIGUE_MAX_PERCENT = 20
    typist = model()
    for _ in range(1500):
        typist.begin_word("word")
        typist.end_word("word")
    assert typist._fatigue == pytest.approx(1.15)
    for _ in range(2000):
        typist.begin_word("word")
        typist.end_word("word")
    assert typist._fatigue == pytest.approx(1.20)


def test_auto_detect_uses_detected_layout(monkeypatch):
    config.cfg.ERGONOMICS_AUTO_DETECT_LAYOUT = True
    config.cfg.KEYBOARD_LAYOUT = "colemak"
    monkeypatch.setattr(ergonomics, "detect_layout", lambda: "qwerty")
    assert ergonomics.effective_layout() == "qwerty"
    report = ergonomics.layout_report()
    assert report == {
        "detected": "qwerty",
        "configured": "colemak",
        "effective": "qwerty",
        "auto": True,
    }


def test_auto_detect_falls_back_to_configured_layout(monkeypatch):
    config.cfg.ERGONOMICS_AUTO_DETECT_LAYOUT = True
    config.cfg.KEYBOARD_LAYOUT = "colemak"
    monkeypatch.setattr(ergonomics, "detect_layout", lambda: None)
    assert ergonomics.effective_layout() == "colemak"


def test_auto_detect_can_be_disabled(monkeypatch):
    config.cfg.ERGONOMICS_AUTO_DETECT_LAYOUT = False
    config.cfg.KEYBOARD_LAYOUT = "azerty"
    monkeypatch.setattr(ergonomics, "detect_layout", lambda: "qwerty")
    assert ergonomics.effective_layout() == "azerty"


def test_known_windows_layout_ids(monkeypatch):
    monkeypatch.setattr(ergonomics, "_registry_layout_name", lambda klid: "")
    for klid, expected in [
        ("00000409", "qwerty"),
        ("00010409", "dvorak"),
        ("0000040C", "azerty"),
        ("0000080C", "azerty"),
    ]:
        monkeypatch.setattr(ergonomics, "_windows_layout_id", lambda klid=klid: klid)
        assert ergonomics.detect_layout() == expected


def test_windows_registry_name_detects_colemak(monkeypatch):
    monkeypatch.setattr(ergonomics, "_windows_layout_id", lambda: "A0000409")
    monkeypatch.setattr(ergonomics, "_registry_layout_name", lambda klid: "Colemak")
    assert ergonomics.detect_layout() == "colemak"


def test_unknown_windows_layout_falls_back(monkeypatch):
    monkeypatch.setattr(ergonomics, "_windows_layout_id", lambda: "00000499")
    monkeypatch.setattr(ergonomics, "_registry_layout_name", lambda klid: "")
    assert ergonomics.detect_layout() is None
