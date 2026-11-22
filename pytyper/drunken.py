"""Occasional human typing mistakes ("drunken" mode).

A word is finished with one wrong key (a neighbour on the active layout), a
dropped letter or a doubled letter; the typer then notices, backspaces over
what it typed and types the word correctly.
"""

import math
import random
from collections import namedtuple

from . import config

Mistake = namedtuple("Mistake", "text kind position")

# Chance that any single word gets mistyped, before the long-word boost.
LEVELS = {"low": 0.02, "medium": 0.05, "high": 0.10, "extreme": 0.18}

# Rows of each layout; the second value is the horizontal offset of the row.
LAYOUTS = {
    "dvorak": (
        ("`1234567890[]", 0.0),
        ("',.pyfgcrl/=\\", 0.0),
        ("aoeuidhtns-", 0.25),
        (";qjkxbmwvz", 0.50),
    ),
    "qwerty": (
        ("`1234567890-=", 0.0),
        ("qwertyuiop[]\\", 0.0),
        ("asdfghjkl;'", 0.25),
        ("zxcvbnm,./", 0.75),
    ),
    "colemak": (
        ("`1234567890-=", 0.0),
        ("qwfpgjluy;[]\\", 0.0),
        ("arstdhneio'", 0.25),
        ("zxcvbkm,./", 0.75),
    ),
    "azerty": (
        ("&é\"'(-è_çà)=", 0.0),
        ("azertyuiop^$", 0.0),
        ("qsdfghjklmù", 0.25),
        ("wxcvbn,;:!", 0.75),
    ),
}

_MAX_DISTANCE = 1.45
_neighbour_cache = {}


def layout_names():
    return list(LAYOUTS)


def neighbours(layout):
    """Map every letter/digit to the keys next to it on `layout`."""
    key = (layout or "qwerty").strip().lower()
    if key in _neighbour_cache:
        return _neighbour_cache[key]

    rows = LAYOUTS.get(key) or LAYOUTS["qwerty"]
    keys = []
    for row_index, (row, offset) in enumerate(rows):
        for column, char in enumerate(row):
            keys.append((char, float(row_index), column + offset))

    mapping = {}
    for char, row, column in keys:
        if not char.isalnum():
            continue
        close = []
        for other, other_row, other_column in keys:
            if other == char or not other.isalnum():
                continue
            if abs(other_row - row) > 1:
                continue
            if math.hypot(other_column - column, other_row - row) <= _MAX_DISTANCE:
                close.append(other)
        if close:
            mapping[char] = tuple(close)

    _neighbour_cache[key] = mapping
    return mapping


class DrunkenTypist:
    """Decides when and how a word is mistyped."""

    def chance(self, word):
        cfg = config.cfg
        base = LEVELS.get(str(getattr(cfg, "DRUNKEN_LEVEL", "low")).lower(), LEVELS["low"])
        length = sum(1 for char in word if char.isalnum())
        minimum = max(1, int(getattr(cfg, "DRUNKEN_LONG_WORD_MIN", 6)))
        boost = float(getattr(cfg, "DRUNKEN_LONG_WORD_BOOST_PERCENT", 50)) / 100.0
        if length < minimum:
            # Short words are mostly typed correctly, long ones carry the show.
            factor = 0.35 + 0.65 * (length / float(minimum))
        else:
            factor = 1.0 + boost * min(2.0, (length - minimum) / float(minimum))
        return min(0.6, base * factor)

    def _kinds(self, word):
        cfg = config.cfg
        kinds = []
        if getattr(cfg, "DRUNKEN_MISTAKE_SUBSTITUTE", True):
            kinds.append("substitute")
        if getattr(cfg, "DRUNKEN_MISTAKE_OMIT", True) and len(word) > 2:
            kinds.append("omit")
        if getattr(cfg, "DRUNKEN_MISTAKE_DOUBLE", True):
            kinds.append("double")
        random.shuffle(kinds)
        return kinds

    def _build(self, kind, word, keys):
        positions = [index for index, char in enumerate(word) if char.isalnum()]
        if not positions:
            return None
        index = random.choice(positions)
        char = word[index]

        if kind == "substitute":
            options = keys.get(char.lower())
            if not options:
                return None
            replacement = random.choice(options)
            if char.isupper():
                replacement = replacement.upper()
            text = word[:index] + replacement + word[index + 1:]
        elif kind == "omit":
            text = word[:index] + word[index + 1:]
        elif kind == "double":
            text = word[:index] + char + word[index:]
        else:  # pragma: no cover - defensive
            return None

        if text == word or not text:
            return None
        return Mistake(text, kind, index)

    def plan(self, word):
        """Return the mistyped version of `word`, or None to type it correctly."""
        cfg = config.cfg
        if not word or not getattr(cfg, "DRUNKEN_ENABLED", True):
            return None
        if random.random() >= self.chance(word):
            return None
        keys = neighbours(getattr(cfg, "KEYBOARD_LAYOUT", "qwerty"))
        for kind in self._kinds(word):
            mistake = self._build(kind, word, keys)
            if mistake is not None:
                return mistake
        return None