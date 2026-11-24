"""Tests for the drunken typo generator (no driver required)."""

import random

import pytest

from pytyper import config
from pytyper.drunken import MAX_CHANCE, LAYOUTS, DrunkenTypist, neighbours

WORDS = ["consideration", "hello", "python", "coffee", "abc123", "implementation"]


@pytest.fixture(autouse=True)
def drunken_defaults():
    snapshot = dict(vars(config.cfg))
    config.cfg.DRUNKEN_ENABLED = True
    config.cfg.DRUNKEN_LEVEL = "extreme"
    config.cfg.DRUNKEN_LONG_WORD_MIN = 6
    config.cfg.DRUNKEN_LONG_WORD_BOOST_PERCENT = 50
    config.cfg.KEYBOARD_LAYOUT = "dvorak"
    config.cfg.DRUNKEN_MISTAKE_SUBSTITUTE = True
    config.cfg.DRUNKEN_MISTAKE_TRANSPOSE = True
    config.cfg.DRUNKEN_MISTAKE_OMIT = True
    config.cfg.DRUNKEN_MISTAKE_DOUBLE = True
    yield
    for key, value in snapshot.items():
        setattr(config.cfg, key, value)


def test_chance_is_bounded_and_grows_with_length():
    typist = DrunkenTypist(random.Random(1))
    values = [typist.chance("x" * length) for length in range(1, 30)]
    assert all(0.0 <= value <= MAX_CHANCE for value in values)
    assert values[-1] >= values[0]


def test_chance_is_capped_for_extreme_settings():
    config.cfg.DRUNKEN_LEVEL = "extreme"
    config.cfg.DRUNKEN_LONG_WORD_BOOST_PERCENT = 200
    typist = DrunkenTypist(random.Random(1))
    assert typist.chance("x" * 200) == pytest.approx(MAX_CHANCE)


def test_word_at_threshold_already_gets_the_boost():
    config.cfg.DRUNKEN_LONG_WORD_MIN = 6
    config.cfg.DRUNKEN_LONG_WORD_BOOST_PERCENT = 50
    typist = DrunkenTypist(random.Random(1))
    assert typist.chance("abcdef") > typist.chance("abcde")


@pytest.mark.parametrize("layout", LAYOUTS)
def test_neighbours_are_typable_and_same_class(layout):
    mapping = neighbours(layout)
    assert mapping
    for char, close in mapping.items():
        assert char.isascii() and char.isalnum()
        for other in close:
            assert other.isascii() and other.isalnum()
            assert other != char
            assert other.isdigit() == char.isdigit()


@pytest.mark.parametrize("kind", ["substitute", "transpose", "omit", "double"])
def test_build_creates_exactly_one_small_edit(kind):
    typist = DrunkenTypist(random.Random(7))
    keys = neighbours("dvorak")
    for word in WORDS:
        mistake = typist._build(kind, word, keys)
        assert mistake is not None, (kind, word)
        assert mistake.kind == kind
        assert mistake.text != word

        if kind == "substitute":
            assert len(mistake.text) == len(word)
            differing = [i for i, (a, b) in enumerate(zip(word, mistake.text)) if a != b]
            assert len(differing) == 1
            index = differing[0]
            assert mistake.text[index].isdigit() == word[index].isdigit()
        elif kind == "transpose":
            assert len(mistake.text) == len(word)
            swaps = [
                i for i in range(len(word) - 1)
                if mistake.text[i] == word[i + 1] and mistake.text[i + 1] == word[i]
                and mistake.text[:i] == word[:i]
                and mistake.text[i + 2:] == word[i + 2:]
            ]
            assert swaps
        elif kind == "omit":
            assert len(mistake.text) == len(word) - 1
            assert any(mistake.text == word[:i] + word[i + 1:] for i in range(len(word)))
        else:  # double
            assert len(mistake.text) == len(word) + 1
            assert any(mistake.text == word[:i] + word[i] + word[i:] for i in range(len(word)))


def test_plan_only_uses_enabled_kinds():
    config.cfg.DRUNKEN_MISTAKE_OMIT = False
    config.cfg.DRUNKEN_MISTAKE_DOUBLE = False
    typist = DrunkenTypist(random.Random(3))
    kinds = set()
    for _ in range(800):
        mistake = typist.plan("consideration")
        if mistake is not None:
            kinds.add(mistake.kind)
    assert kinds
    assert kinds <= {"substitute", "transpose"}


def test_plan_is_silent_when_disabled():
    config.cfg.DRUNKEN_ENABLED = False
    typist = DrunkenTypist(random.Random(0))
    assert all(typist.plan("consideration") is None for _ in range(100))


def test_plan_keeps_mood_inside_its_bounds():
    typist = DrunkenTypist(random.Random(5))
    for _ in range(1000):
        typist.plan("consideration")
    assert 0.65 <= typist._mood <= 1.5


def test_preview_lists_examples():
    typist = DrunkenTypist(random.Random(11))
    examples = typist.preview(["implementation", "consideration", "function"], limit=3)
    assert len(examples) == 3
    for example in examples:
        assert example["word"]
        assert example["text"] != example["word"]
        assert example["kind"] in {"substitute", "transpose", "omit", "double"}
