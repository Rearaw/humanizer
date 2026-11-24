"""Physical keyboard geometry shared by the typo and ergonomics engines.

Each layout is described by its unshifted and shifted rows. The helpers below
resolve a character to a key position, hand and finger, and can measure the
travel distance between two keys. Only geometry lives here; timing policy is in
``ergonomics.py`` and typo decisions are in ``drunken.py``.
"""

import math
from collections import namedtuple
from functools import lru_cache

Key = namedtuple("Key", "char row column hand finger shift")

DEFAULT_LAYOUT = "dvorak"

# Rows of each layout; the second value is the horizontal offset of the row.
UNSHIFTED = {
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

SHIFTED = {
    "dvorak": (
        ("~!@#$%^&*(){}", 0.0),
        ('"<>PYFGCRL?+|', 0.0),
        ("AOEUIDHTNS_", 0.25),
        (":QJKXBMWVZ", 0.50),
    ),
    "qwerty": (
        ("~!@#$%^&*()_+", 0.0),
        ("QWERTYUIOP{}|", 0.0),
        ('ASDFGHJKL:"', 0.25),
        ("ZXCVBNM<>?", 0.75),
    ),
    "colemak": (
        ("~!@#$%^&*()_+", 0.0),
        ("QWFPGJLUY:{}|", 0.0),
        ('ARSTDHNEIO"', 0.25),
        ("ZXCVBKM<>?", 0.75),
    ),
    "azerty": (
        ("1234567890°+", 0.0),
        ("AZERTYUIOP¨£", 0.0),
        ("QSDFGHJKLM%", 0.25),
        ("WXCVBN?./§", 0.75),
    ),
}

# Backwards-compatible alias: the typo engine only uses unshifted keys.
LAYOUTS = UNSHIFTED

MAX_NEIGHBOUR_DISTANCE = 1.45

# Physical row/column of keys that do not appear in the letter rows.
SPACE = Key(" ", 3.4, 4.5, "T", "thumb", False)
ENTER = Key("\n", 2.0, 11.5, "R", "pinky", False)
TAB = Key("\t", 1.0, -1.0, "L", "pinky", False)
BACKSPACE = Key("\b", 0.0, 11.5, "R", "pinky", False)
SPECIAL_KEYS = {" ": SPACE, "\n": ENTER, "\t": TAB, "\b": BACKSPACE}

_FINGERS = (
    ("L", "pinky"), ("L", "ring"), ("L", "middle"), ("L", "index"), ("L", "index"),
    ("R", "index"), ("R", "index"), ("R", "middle"), ("R", "ring"), ("R", "pinky"),
)


def layout_names():
    return list(UNSHIFTED)


def canonical_layout(layout):
    name = (layout or DEFAULT_LAYOUT).strip().lower()
    return name if name in UNSHIFTED else DEFAULT_LAYOUT


def typable(char):
    """True for characters the Interception driver can actually press.

    Accented letters (AZERTY's ``é``/``è``/``ç``/``à``/``ù``) are alphanumeric
    but unknown to the driver, so they must never become a typo replacement.
    """
    return char.isascii() and char.isalnum()


def _hand_and_finger(column):
    if column < 0:
        return "L", "pinky"
    if column < len(_FINGERS):
        return _FINGERS[column]
    return "R", "pinky"


@lru_cache(maxsize=None)
def key_map(layout):
    """Map every printable character of `layout` to a :class:`Key`."""
    name = canonical_layout(layout)
    rows = UNSHIFTED[name]
    shifted_rows = SHIFTED[name]
    mapping = {}

    for row_index, (row, shifted) in enumerate(zip(rows, shifted_rows)):
        offset = row[1]
        for column, char in enumerate(row[0]):
            if not char or char in mapping:
                continue
            hand, finger = _hand_and_finger(column)
            mapping[char] = Key(char, float(row_index), column + offset,
                               hand, finger, False)
        for column, char in enumerate(shifted[0]):
            if not char or char in mapping:
                continue
            hand, finger = _hand_and_finger(column)
            mapping[char] = Key(char, float(row_index), column + offset,
                               hand, finger, True)

    return mapping


def key_for(char, layout=None):
    """Resolve a character to its physical key, or ``None`` if unknown."""
    if char in SPECIAL_KEYS:
        return SPECIAL_KEYS[char]
    mapping = key_map(layout)
    info = mapping.get(char)
    if info is None and len(char) == 1:
        info = mapping.get(char.lower())
        if info is not None and char != char.lower():
            info = info._replace(shift=True)
    return info


def distance(first, second):
    """Physical distance between two :class:`Key` objects, in key units."""
    if first is None or second is None:
        return 0.0
    return math.hypot(second.column - first.column, second.row - first.row)


@lru_cache(maxsize=None)
def neighbours(layout):
    """Map every letter/digit to the keys next to it on `layout`."""
    rows = UNSHIFTED[canonical_layout(layout)]
    keys = []
    for row_index, (row, offset) in enumerate(rows):
        for column, char in enumerate(row):
            if typable(char):
                keys.append((char, float(row_index), column + offset))

    mapping = {}
    for char, row, column in keys:
        close = []
        for other, other_row, other_column in keys:
            if other == char or other.isdigit() != char.isdigit():
                continue
            if abs(other_row - row) > 1:
                continue
            if math.hypot(other_column - column, other_row - row) <= MAX_NEIGHBOUR_DISTANCE:
                close.append(other)
        if close:
            mapping[char] = tuple(close)

    return mapping
