"""Settings metadata for the web UI: grouping, ranges, presets and validation."""

from . import config

_ENTRIES = [
    {
        "key": "BASE_CHAR_DELAY_MS",
        "group": "basic",
        "label": "Typing speed",
        "help": "Average delay between characters. Higher is slower and looks more human.",
        "unit": "ms",
        "min": 10,
        "max": 400,
        "step": 5,
    },
    {
        "key": "THINK_PAUSE_MIN_MS",
        "group": "basic",
        "label": "Thinking pause (min)",
        "help": "Shortest pause after a word, as if you were thinking.",
        "unit": "ms",
        "min": 50,
        "max": 5000,
        "step": 50,
    },
    {
        "key": "THINK_PAUSE_MAX_MS",
        "group": "basic",
        "label": "Thinking pause (max)",
        "help": "Longest pause after a word.",
        "unit": "ms",
        "min": 100,
        "max": 8000,
        "step": 50,
    },
    {
        "key": "PAUSE_MIN_MS",
        "group": "basic",
        "label": "Block pause (min)",
        "help": "Shortest pause between code blocks or functions.",
        "unit": "s",
        "scale": 1000,
        "min": 500,
        "max": 120000,
        "step": 500,
    },
    {
        "key": "PAUSE_MAX_MS",
        "group": "basic",
        "label": "Block pause (max)",
        "help": "Longest pause between code blocks. Scales with block size.",
        "unit": "s",
        "scale": 1000,
        "min": 1000,
        "max": 600000,
        "step": 500,
    },
    {
        "key": "MOUSE_PROBABILITY_PERCENT",
        "group": "basic",
        "label": "Mouse activity chance",
        "help": "Chance of a mouse action during a block pause. Lower is safer while you work.",
        "unit": "%",
        "min": 0,
        "max": 100,
        "step": 5,
    },
    {
        "key": "START_DELAY_MS",
        "group": "basic",
        "label": "Start countdown",
        "help": "Seconds to focus the target window (VS Code) before typing starts.",
        "unit": "s",
        "scale": 1000,
        "min": 0,
        "max": 30000,
        "step": 500,
    },
    {
        "key": "TAB_SPACES",
        "group": "basic",
        "label": "Spaces per Tab",
        "help": "Tabs are typed as this many spaces.",
        "unit": "spaces",
        "min": 0,
        "max": 8,
        "step": 1,
    },
    {
        "key": "VSCODE_WINDOW_MODE",
        "group": "basic",
        "label": "VS Code window",
        "help": "How to show the target window before typing starts. Full screen is the safest; Zen mode hides the editor chrome too.",
        "kind": "select",
        "options": [
            {"value": "fullscreen", "label": "Full screen"},
            {"value": "zen", "label": "Zen mode"},
            {"value": "off", "label": "Leave as is"},
        ],
        "recommended": "fullscreen",
    },
    {
        "key": "MIN_CHAR_DELAY_MS",
        "group": "advanced",
        "label": "Fastest character delay",
        "help": "Lower bound for the per-character delay.",
        "unit": "ms",
        "min": 5,
        "max": 500,
        "step": 1,
    },
    {
        "key": "MAX_CHAR_DELAY_MS",
        "group": "advanced",
        "label": "Slowest character delay",
        "help": "Upper bound for the per-character delay.",
        "unit": "ms",
        "min": 20,
        "max": 1000,
        "step": 5,
    },
    {
        "key": "THINK_EVERY_MIN_WORDS",
        "group": "advanced",
        "label": "Words between thoughts (min)",
        "help": "Fewest words typed before a thinking pause can happen.",
        "unit": "words",
        "min": 1,
        "max": 50,
        "step": 1,
    },
    {
        "key": "THINK_EVERY_MAX_WORDS",
        "group": "advanced",
        "label": "Words between thoughts (max)",
        "help": "Most words typed before a thinking pause happens.",
        "unit": "words",
        "min": 1,
        "max": 100,
        "step": 1,
    },
    {
        "key": "MOUSE_MOVE_DURATION_MS",
        "group": "advanced",
        "label": "Mouse move duration",
        "help": "How long a human-like pyclick movement takes.",
        "unit": "ms",
        "min": 50,
        "max": 3000,
        "step": 25,
    },
    {
        "key": "MOUSE_CURVE_POINTS",
        "group": "advanced",
        "label": "Mouse curve points",
        "help": "Points sampled from the pyclick curve. More points look smoother.",
        "unit": "points",
        "min": 10,
        "max": 120,
        "step": 1,
    },
    {
        "key": "MOUSE_CURVE_KNOTS",
        "group": "advanced",
        "label": "Mouse curve knots",
        "help": "Bezier control knots pyclick uses to bend the path.",
        "unit": "knots",
        "min": 1,
        "max": 5,
        "step": 1,
    },
    {
        "key": "MOUSE_MAX_STEP_PX",
        "group": "advanced",
        "label": "Mouse path resolution",
        "help": "Longest distance between cursor samples. Smaller follows the pyclick curve more closely.",
        "unit": "px",
        "min": 2,
        "max": 40,
        "step": 1,
    },
    {
        "key": "THINK_SCROLL_PROBABILITY_PERCENT",
        "group": "advanced",
        "label": "Scroll while thinking",
        "help": "Chance of scrolling the wheel during a short thinking pause.",
        "unit": "%",
        "min": 0,
        "max": 100,
        "step": 5,
    },
    {
        "key": "VERIFY_TYPED_LINES",
        "group": "advanced",
        "label": "Verify typed lines",
        "help": "After each line, select it, copy it and compare with the source; "
                "mismatches (auto-complete, auto-brackets) are deleted and retyped slowly.",
        "kind": "bool",
        "recommended": True,
    },
    {
        "key": "VERIFY_RETRY_EXTRA_MS",
        "group": "advanced",
        "label": "Correction typing delay",
        "help": "Extra delay per character when a line has to be retyped.",
        "unit": "ms",
        "min": 0,
        "max": 1000,
        "step": 10,
        "recommended": 100,
    },
    {
        "key": "VERIFY_MAX_RETRIES",
        "group": "advanced",
        "label": "Correction attempts",
        "help": "How many times a mismatching line is retried before moving on.",
        "unit": "tries",
        "min": 1,
        "max": 5,
        "step": 1,
        "recommended": 2,
    },
    {
        "key": "UNIT_FALLBACK_LINES",
        "group": "advanced",
        "label": "Fallback block size",
        "help": "Lines per block when the parser cannot detect functions.",
        "unit": "lines",
        "min": 5,
        "max": 200,
        "step": 1,
    },
    {
        "key": "DRUNKEN_ENABLED",
        "group": "drunken",
        "label": "Drunken typing",
        "help": "Finish some words with a wrong key, a dropped letter or a doubled letter, "
                "then backspace over the word and type it correctly.",
        "kind": "bool",
        "recommended": True,
    },
    {
        "key": "KEYBOARD_LAYOUT",
        "group": "drunken",
        "label": "Keyboard layout",
        "help": "Which keys count as 'next to' each other when a letter is mistyped.",
        "kind": "select",
        "options": [
            {"value": "dvorak", "label": "Dvorak"},
            {"value": "qwerty", "label": "QWERTY"},
            {"value": "colemak", "label": "Colemak"},
            {"value": "azerty", "label": "AZERTY"},
        ],
        "recommended": "dvorak",
    },
    {
        "key": "DRUNKEN_LEVEL",
        "group": "drunken",
        "label": "Randomness",
        "help": "How often words are mistyped: low ~2 %, medium ~5 %, high ~10 %, extreme ~18 % "
                "of words, before the long-word boost.",
        "kind": "select",
        "options": [
            {"value": "low", "label": "Low"},
            {"value": "medium", "label": "Medium"},
            {"value": "high", "label": "High"},
            {"value": "extreme", "label": "Extreme"},
        ],
        "recommended": "medium",
    },
    {
        "key": "DRUNKEN_LONG_WORD_BOOST_PERCENT",
        "group": "drunken",
        "label": "Long word bias",
        "help": "Extra chance for words longer than the threshold below.",
        "unit": "%",
        "min": 0,
        "max": 200,
        "step": 10,
        "recommended": 50,
    },
    {
        "key": "DRUNKEN_LONG_WORD_MIN",
        "group": "drunken",
        "label": "Long word threshold",
        "help": "Words at least this long start getting the extra chance.",
        "unit": "chars",
        "min": 3,
        "max": 15,
        "step": 1,
        "recommended": 6,
    },
    {
        "key": "DRUNKEN_MISTAKE_SUBSTITUTE",
        "group": "drunken",
        "label": "Wrong neighbouring key",
        "help": "Type the key next to the intended one instead (a → o on Dvorak).",
        "kind": "bool",
        "recommended": True,
    },
    {
        "key": "DRUNKEN_MISTAKE_OMIT",
        "group": "drunken",
        "label": "Drop a letter",
        "help": "Skip one letter of the word.",
        "kind": "bool",
        "recommended": True,
    },
    {
        "key": "DRUNKEN_MISTAKE_DOUBLE",
        "group": "drunken",
        "label": "Double a letter",
        "help": "Type one letter twice.",
        "kind": "bool",
        "recommended": True,
    },
    {
        "key": "DRUNKEN_PAUSE_MS",
        "group": "drunken",
        "label": "Notice delay",
        "help": "Pause after the wrong word before it is deleted and retyped.",
        "unit": "ms",
        "min": 0,
        "max": 3000,
        "step": 25,
        "recommended": 350,
    },
    {
        "key": "DRUNKEN_RETYPE_EXTRA_MS",
        "group": "drunken",
        "label": "Correction typing delay",
        "help": "Extra delay per character while the word is retyped correctly.",
        "unit": "ms",
        "min": 0,
        "max": 500,
        "step": 5,
        "recommended": 45,
    },
]

PRESETS = {
    "natural": {
        "label": "Natural",
        "hint": "Recommended: balanced speed and human rhythm",
        "values": {
            "BASE_CHAR_DELAY_MS": 65,
            "MIN_CHAR_DELAY_MS": 30,
            "MAX_CHAR_DELAY_MS": 180,
            "THINK_PAUSE_MIN_MS": 250,
            "THINK_PAUSE_MAX_MS": 1100,
            "THINK_EVERY_MIN_WORDS": 4,
            "THINK_EVERY_MAX_WORDS": 10,
            "TAB_SPACES": 4,
            "PAUSE_MIN_MS": 6000,
            "PAUSE_MAX_MS": 45000,
            "MOUSE_PROBABILITY_PERCENT": 25,
            "MOUSE_MOVE_DURATION_MS": 450,
            "MOUSE_CURVE_POINTS": 45,
            "MOUSE_CURVE_KNOTS": 2,
            "MOUSE_MAX_STEP_PX": 6,
            "THINK_SCROLL_PROBABILITY_PERCENT": 20,
            "UNIT_FALLBACK_LINES": 20,
            "START_DELAY_MS": 5000,
            "VSCODE_WINDOW_MODE": "fullscreen",
        },
    },
    "fast": {
        "label": "Fast",
        "hint": "Quick runs: less realistic, finishes sooner",
        "values": {
            "BASE_CHAR_DELAY_MS": 35,
            "MIN_CHAR_DELAY_MS": 20,
            "MAX_CHAR_DELAY_MS": 110,
            "THINK_PAUSE_MIN_MS": 150,
            "THINK_PAUSE_MAX_MS": 600,
            "THINK_EVERY_MIN_WORDS": 6,
            "THINK_EVERY_MAX_WORDS": 12,
            "TAB_SPACES": 4,
            "PAUSE_MIN_MS": 2500,
            "PAUSE_MAX_MS": 15000,
            "MOUSE_PROBABILITY_PERCENT": 15,
            "MOUSE_MOVE_DURATION_MS": 280,
            "MOUSE_CURVE_POINTS": 30,
            "MOUSE_CURVE_KNOTS": 2,
            "MOUSE_MAX_STEP_PX": 8,
            "THINK_SCROLL_PROBABILITY_PERCENT": 10,
            "UNIT_FALLBACK_LINES": 20,
            "START_DELAY_MS": 4000,
            "VSCODE_WINDOW_MODE": "fullscreen",
        },
    },
    "careful": {
        "label": "Careful",
        "hint": "Slow and deliberate, closest to a tired human",
        "values": {
            "BASE_CHAR_DELAY_MS": 95,
            "MIN_CHAR_DELAY_MS": 45,
            "MAX_CHAR_DELAY_MS": 240,
            "THINK_PAUSE_MIN_MS": 400,
            "THINK_PAUSE_MAX_MS": 1600,
            "THINK_EVERY_MIN_WORDS": 3,
            "THINK_EVERY_MAX_WORDS": 8,
            "TAB_SPACES": 4,
            "PAUSE_MIN_MS": 10000,
            "PAUSE_MAX_MS": 70000,
            "MOUSE_PROBABILITY_PERCENT": 35,
            "MOUSE_MOVE_DURATION_MS": 650,
            "MOUSE_CURVE_POINTS": 60,
            "MOUSE_CURVE_KNOTS": 3,
            "MOUSE_MAX_STEP_PX": 5,
            "THINK_SCROLL_PROBABILITY_PERCENT": 30,
            "UNIT_FALLBACK_LINES": 20,
            "START_DELAY_MS": 6000,
            "VSCODE_WINDOW_MODE": "fullscreen",
        },
    },
}

RECOMMENDED_PRESET = "natural"


def _with_recommended(entry: dict) -> dict:
    data = {"scale": 1, **entry}
    if "recommended" not in data:
        data["recommended"] = PRESETS[RECOMMENDED_PRESET]["values"][entry["key"]]
    return data


def schema() -> list:
    return [_with_recommended(entry) for entry in _ENTRIES]


def recommended_values() -> dict:
    return dict(PRESETS[RECOMMENDED_PRESET]["values"])


def preset_list() -> list:
    return [
        {"name": name, "label": preset["label"], "hint": preset["hint"],
         "recommended": name == RECOMMENDED_PRESET}
        for name, preset in PRESETS.items()
    ]


def _coerce(entry: dict, value):
    if entry.get("kind") == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if entry.get("kind") == "select":
        value = str(value or "").strip().lower()
        allowed = {option["value"] for option in entry.get("options", [])}
        if value not in allowed:
            raise ValueError("unsupported option")
        return value
    if isinstance(value, str):
        value = value.strip()
        if not value:
            raise ValueError("empty value")
    number = int(float(value))
    number = max(entry["min"], min(entry["max"], number))
    return number


def _fix_pair(warnings: list, low_key: str, high_key: str):
    low = getattr(config.cfg, low_key)
    high = getattr(config.cfg, high_key)
    if low > high:
        setattr(config.cfg, high_key, low)
        warnings.append(f"{high_key} was raised to match {low_key}.")


def apply(data: dict) -> list:
    """Apply user supplied settings, clamped to the schema. Returns warnings."""
    warnings = []
    entries = {entry["key"]: entry for entry in schema()}
    for key, value in (data or {}).items():
        entry = entries.get(key)
        if entry is None:
            continue
        try:
            setattr(config.cfg, key, _coerce(entry, value))
        except (TypeError, ValueError):
            warnings.append(f"{key}: invalid value {value!r}, ignored.")

    _fix_pair(warnings, "MIN_CHAR_DELAY_MS", "MAX_CHAR_DELAY_MS")
    _fix_pair(warnings, "THINK_PAUSE_MIN_MS", "THINK_PAUSE_MAX_MS")
    _fix_pair(warnings, "PAUSE_MIN_MS", "PAUSE_MAX_MS")
    _fix_pair(warnings, "THINK_EVERY_MIN_WORDS", "THINK_EVERY_MAX_WORDS")
    return warnings


def apply_preset(name: str) -> list:
    preset = PRESETS.get(name)
    if preset is None:
        return [f"Unknown preset: {name}"]
    return apply(preset["values"])
