"""Occasional human typing mistakes ("drunken" mode).

A word is finished with one wrong key (a neighbour on the active layout), two
swapped letters, a dropped letter or a doubled letter; the typer then notices,
backspaces over what it typed and types the word correctly.
"""

import random
from collections import namedtuple

from . import config
from .keyboard import DEFAULT_LAYOUT, LAYOUTS, layout_names, neighbours
from .keyboard import typable as _typable

Mistake = namedtuple("Mistake", "text kind position")

# Chance that an average word gets mistyped, before the long-word boost.
LEVELS = {"low": 0.02, "medium": 0.05, "high": 0.10, "extreme": 0.18}

# No setting may push the per-word chance above this value.
MAX_CHANCE = 0.30

# Relative frequency of each mistake kind. Humans mostly hit a neighbour key or
# swap two letters; dropped and doubled letters are rarer.
KIND_WEIGHTS = {
    "substitute": 45,
    "transpose": 30,
    "omit": 15,
    "double": 10,
}


class DrunkenTypist:
    """Decides when and how a word is mistyped."""

    def __init__(self, rng=None):
        # Injectable RNG keeps the behaviour deterministic in tests.
        self._random = random if rng is None else rng
        self._mood = 1.0

    def chance(self, word):
        """Probability that `word` is mistyped, ignoring the drift below."""
        cfg = config.cfg
        base = LEVELS.get(str(getattr(cfg, "DRUNKEN_LEVEL", "medium")).lower(),
                          LEVELS["medium"])
        length = sum(1 for char in word if char.isalnum())
        minimum = max(1, int(getattr(cfg, "DRUNKEN_LONG_WORD_MIN", 6)))
        boost = float(getattr(cfg, "DRUNKEN_LONG_WORD_BOOST_PERCENT", 50)) / 100.0
        if length < minimum:
            # Short words are mostly typed correctly, long ones carry the show.
            factor = 0.35 + 0.65 * (length / float(minimum))
        else:
            # The +1 means a word exactly at the threshold already gets a
            # little boost, matching the "at least this long" help text.
            factor = 1.0 + boost * ((length - minimum + 1) / float(minimum))
        return min(MAX_CHANCE, base * factor)

    def _kinds(self, word):
        cfg = config.cfg
        kinds = []
        if getattr(cfg, "DRUNKEN_MISTAKE_SUBSTITUTE", True):
            kinds.append("substitute")
        if getattr(cfg, "DRUNKEN_MISTAKE_TRANSPOSE", True) and len(word) > 1:
            kinds.append("transpose")
        if getattr(cfg, "DRUNKEN_MISTAKE_OMIT", True) and len(word) > 2:
            kinds.append("omit")
        if getattr(cfg, "DRUNKEN_MISTAKE_DOUBLE", True):
            kinds.append("double")

        # Weighted order, so the most human mistakes are tried first.
        order = []
        while kinds:
            weights = [KIND_WEIGHTS[kind] for kind in kinds]
            kind = self._random.choices(kinds, weights=weights, k=1)[0]
            order.append(kind)
            kinds.remove(kind)
        return order

    @staticmethod
    def _already_doubled(word, index):
        char = word[index].lower()
        if index > 0 and word[index - 1].lower() == char:
            return True
        return index + 1 < len(word) and word[index + 1].lower() == char

    def _build(self, kind, word, keys):
        positions = [index for index, char in enumerate(word) if char.isalnum()]
        if not positions:
            return None

        if kind == "transpose":
            swaps = [
                index for index in positions
                if index + 1 < len(word)
                and _typable(word[index + 1])
                and word[index + 1].lower() != word[index].lower()
                and word[index + 1].isdigit() == word[index].isdigit()
            ]
            if not swaps:
                return None
            index = self._random.choice(swaps)
            text = word[:index] + word[index + 1] + word[index] + word[index + 2:]
            return Mistake(text, kind, index)

        if kind == "double":
            # Avoid creating a triple letter; prefer the end of the word, as
            # people usually duplicate the last key before noticing.
            safe = [index for index in positions if not self._already_doubled(word, index)]
            pool = safe or positions
            if self._random.random() < 0.5:
                index = pool[-1]
            else:
                index = self._random.choice(pool)
        else:
            index = self._random.choice(positions)
        char = word[index]

        if kind == "substitute":
            options = keys.get(char.lower())
            if not options:
                return None
            replacement = self._random.choice(options)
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

        # Small random drift makes typos cluster a little (tired spells)
        # instead of behaving like an independent coin flip every word.
        self._mood = min(1.5, max(0.65, self._mood + self._random.uniform(-0.05, 0.05)))
        rate = min(MAX_CHANCE, self.chance(word) * self._mood)
        if self._random.random() >= rate:
            return None

        keys = neighbours(getattr(cfg, "KEYBOARD_LAYOUT", DEFAULT_LAYOUT))
        for kind in self._kinds(word):
            mistake = self._build(kind, word, keys)
            if mistake is not None:
                return mistake
        return None

    def preview(self, words, limit=8):
        """Return one example per enabled mistake kind, for the settings UI."""
        if not getattr(config.cfg, "DRUNKEN_ENABLED", True):
            return []
        keys = neighbours(getattr(config.cfg, "KEYBOARD_LAYOUT", DEFAULT_LAYOUT))
        examples = []
        for word in words:
            for kind in self._kinds(word):
                mistake = self._build(kind, word, keys)
                if mistake is not None:
                    examples.append({"word": word, "text": mistake.text, "kind": mistake.kind})
                    break
            if len(examples) >= limit:
                break
        return examples
