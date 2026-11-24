"""Make source text safe for the Interception driver.

The driver can press printable ASCII (32-126) plus tab, newline and carriage
return. Anything else raises ``UnknownKeyError`` and would abort a typing
session, so unsupported characters are either replaced by a sensible ASCII
equivalent or skipped. The skip count is reported by the web UI.
"""

from collections import Counter
from dataclasses import dataclass

# Exactly the characters Interception maps to a physical key.
PRINTABLE = frozenset(chr(code) for code in range(32, 127))
WHITESPACE = frozenset("\t\n\r")
SUPPORTED = PRINTABLE | WHITESPACE

# Typographic characters that appear in real source files and have an obvious
# ASCII meaning. Keys are the input character, values the replacement.
REPLACEMENTS = {
    "\u2018": "'",    # left single quote
    "\u2019": "'",    # right single quote / apostrophe
    "\u201a": "'",    # single low quote
    "\u201b": "'",    # single high-reversed quote
    "\u2032": "'",    # prime
    "\u201c": '"',    # left double quote
    "\u201d": '"',    # right double quote
    "\u201e": '"',    # double low quote
    "\u201f": '"',    # double high-reversed quote
    "\u2033": '"',    # double prime
    "\u00ab": '"',    # left guillemet
    "\u00bb": '"',    # right guillemet
    "\u2013": "-",    # en dash
    "\u2014": "-",    # em dash
    "\u2015": "-",    # horizontal bar
    "\u2212": "-",    # minus sign
    "\u2026": "...",  # ellipsis
    "\u2022": "*",    # bullet
    "\u00b7": "*",    # middle dot
    "\u2192": "->",   # right arrow
    "\u2190": "<-",   # left arrow
    "\u2191": "^",    # up arrow
    "\u2193": "v",    # down arrow
    "\u21d2": "=>",   # rightwards double arrow
    "\u21d0": "<=",   # leftwards double arrow
    "\u00d7": "x",    # multiplication sign
    "\u00f7": "/",    # division sign
    "\u2264": "<=",   # less-than or equal
    "\u2265": ">=",   # greater-than or equal
    "\u2260": "!=",   # not equal
    "\u00a0": " ",    # non-breaking space
    "\u2007": " ",    # figure space
    "\u2009": " ",    # thin space
    "\u200a": " ",    # hair space
    "\u202f": " ",    # narrow no-break space
    "\u205f": " ",    # medium mathematical space
    "\u3000": " ",    # ideographic space
    "\ufeff": "",     # byte order mark
    "\u200b": "",     # zero-width space
    "\u200c": "",     # zero-width non-joiner
    "\u200d": "",     # zero-width joiner
    "\u2060": "",     # word joiner
}


def is_supported(char: str) -> bool:
    """True when Interception can press this single character."""
    return len(char) == 1 and char in SUPPORTED


@dataclass
class SanitizeResult:
    text: str
    skipped: Counter
    normalized: Counter

    @property
    def skipped_total(self) -> int:
        return sum(self.skipped.values())

    @property
    def normalized_total(self) -> int:
        return sum(self.normalized.values())

    def report(self, limit: int = 10) -> dict:
        """JSON friendly summary for the web UI."""
        skipped = [
            {"char": char, "count": count}
            for char, count in self.skipped.most_common(limit)
        ]
        normalized = [
            {"char": char, "count": count}
            for char, count in self.normalized.most_common(limit)
        ]
        return {
            "skipped": self.skipped_total,
            "normalized": self.normalized_total,
            "skipped_chars": skipped,
            "normalized_chars": normalized,
        }


def sanitize(text: str, normalize: bool = True) -> SanitizeResult:
    """Return the part of ``text`` the driver can type.

    Line endings are normalised to ``\\n`` first, then typographic characters
    are converted to ASCII when ``normalize`` is true. Any remaining character
    the driver cannot press is dropped and counted instead of raising.
    """
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")

    out = []
    skipped = Counter()
    normalized = Counter()

    for char in text:
        if char in SUPPORTED:
            out.append(char)
            continue

        replacement = REPLACEMENTS.get(char) if normalize else None
        if replacement is not None and all(c in SUPPORTED for c in replacement):
            out.append(replacement)
            normalized[char] += 1
        else:
            skipped[char] += 1

    return SanitizeResult("".join(out), skipped, normalized)


def typed_text(text: str, tab_spaces: int = 4) -> str:
    """Text as the typer will actually produce it (tabs expanded to spaces)."""
    spaces = " " * max(0, int(tab_spaces))
    return sanitize(text).text.replace("\t", spaces)
