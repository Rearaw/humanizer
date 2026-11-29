"""Ergonomic inter-key timing driven by physical hand travel.

Every delay is built from the previous key and the next key: distance on the
physical keyboard, same-finger/same-hand effort, number-row reaches, Shift,
repeated keys and repeated words. The model is layout-aware and can auto-detect
the active Windows keyboard layout, falling back to ``KEYBOARD_LAYOUT``.
"""

import random
import sys

from . import config, keyboard

# Windows keyboard layout IDs (KLID) we can map confidently.
_KLID_LAYOUTS = {
    "00000409": "qwerty",
    "00010409": "dvorak",
    "00020409": "qwerty",
    "00030409": "dvorak",
    "00040409": "dvorak",
    "00000809": "qwerty",
    "0000040C": "azerty",
    "0000080C": "azerty",
    "00000407": "qwerty",
    "0000040A": "qwerty",
    "00000410": "qwerty",
    "00000413": "qwerty",
    "00000813": "qwerty",
    "00000416": "qwerty",
    "00000816": "qwerty",
    "00000406": "qwerty",
    "0000040B": "qwerty",
    "0000040F": "qwerty",
    "00000414": "qwerty",
    "00000415": "qwerty",
    "0000041F": "qwerty",
    "00000411": "qwerty",
    "00000412": "qwerty",
    "00000419": "qwerty",
    "00000422": "qwerty",
    "00000423": "qwerty",
}

# Language IDs whose physical keyboards are AZERTY even when the variant is 0.
_AZERTY_LANGS = {"040C", "080C"}
# Language IDs whose physical keyboards are QWERTY/QWERTZ-ish.
_QWERTY_LANGS = {
    "0406", "0407", "0409", "040A", "040B", "040F", "0410", "0411", "0412",
    "0413", "0414", "0415", "0416", "0419", "041F", "0422", "0423", "0813",
    "0816",
}


def _windows_layout_id():
    """Return the active Windows KLID (for example ``00010409``) or ''."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        buffer = ctypes.create_unicode_buffer(9)
        if user32.GetKeyboardLayoutNameW(buffer):
            return buffer.value.strip().upper()
    except Exception:
        return ""
    return ""


def _registry_layout_name(klid):
    """Read the human-readable layout name from the Windows registry."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        path = rf"SYSTEM\CurrentControlSet\Control\Keyboard Layouts\{klid}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            for value_name in ("Layout Display Name", "Layout Text"):
                try:
                    value = winreg.QueryValueEx(key, value_name)[0]
                except OSError:
                    continue
                if isinstance(value, str) and value and not value.startswith("@"):
                    return value
    except Exception:
        return ""
    return ""


def detect_layout():
    """Detect the active Windows layout as a layout name, or ``None``."""
    klid = _windows_layout_id()
    if not klid:
        return None

    name = _registry_layout_name(klid).lower()
    if "colemak" in name:
        return "colemak"
    if "dvorak" in name:
        return "dvorak"
    if "azerty" in name:
        return "azerty"
    if "qwerty" in name or "qwertz" in name:
        return "qwerty"

    if klid in _KLID_LAYOUTS:
        return _KLID_LAYOUTS[klid]

    variant, language = klid[:4], klid[-4:]
    if language in _AZERTY_LANGS:
        return "azerty"
    if language in {"0409"}:
        if variant in {"0001", "0003", "0004"}:
            return "dvorak"
        return "qwerty"
    if language in _QWERTY_LANGS:
        return "qwerty"
    return None


def configured_layout(cfg=None):
    cfg = cfg or config.cfg
    name = str(getattr(cfg, "KEYBOARD_LAYOUT", keyboard.DEFAULT_LAYOUT) or "").strip().lower()
    return name if name in keyboard.LAYOUTS else keyboard.DEFAULT_LAYOUT


def effective_layout(cfg=None):
    """Auto-detected layout when enabled and available, else the configured one."""
    cfg = cfg or config.cfg
    if getattr(cfg, "ERGONOMICS_AUTO_DETECT_LAYOUT", True):
        detected = detect_layout()
        if detected in keyboard.LAYOUTS:
            return detected
    return configured_layout(cfg)


def layout_report(cfg=None):
    cfg = cfg or config.cfg
    detected = detect_layout()
    configured = configured_layout(cfg)
    auto = bool(getattr(cfg, "ERGONOMICS_AUTO_DETECT_LAYOUT", True))
    effective = detected if (auto and detected in keyboard.LAYOUTS) else configured
    return {
        "detected": detected,
        "configured": configured,
        "effective": effective,
        "auto": auto,
    }


def _value(cfg, name, default):
    try:
        return float(getattr(cfg, name, default))
    except (TypeError, ValueError):
        return float(default)


def _strength(cfg):
    return max(0.0, _value(cfg, "ERGONOMICS_STRENGTH_PERCENT", 100)) / 100.0


# The WPM setting describes clean typing speed: five characters are one word.
# Ergonomic costs are centred around this mean so a target of 60 WPM really
# produces about 60 WPM of clean typing instead of an arbitrary base delay.
_WPM_CHARS_PER_WORD = 5.0
_MS_PER_MINUTE = 60000.0
_DEFAULT_ERGONOMIC_BIAS_MS = 35.0
_BIAS_ALPHA = 0.08
_MIN_KEY_DELAY_MS = 10.0
_MAX_KEY_DELAY_MS = 3000.0


def base_delay_ms(cfg=None):
    """Average milliseconds per key for the configured clean WPM."""
    cfg = cfg or config.cfg
    wpm = max(1.0, _value(cfg, "TYPING_WPM", 60))
    return _MS_PER_MINUTE / (wpm * _WPM_CHARS_PER_WORD)


def pair_cost(previous, current, layout=None, cfg=None):
    """Additive ergonomic cost (ms) for pressing `current` after `previous`."""
    cfg = cfg or config.cfg
    strength = _strength(cfg)
    if strength <= 0:
        return 0.0

    previous_key = keyboard.key_for(previous, layout) if previous is not None else keyboard.SPACE
    current_key = keyboard.key_for(current, layout)
    if current_key is None:
        return 0.0

    cost = 0.0
    if previous is not None and previous == current:
        # Repeated keys are fast: no travel, no finger penalty.
        cost -= _value(cfg, "REPEAT_KEY_BONUS_MS", 14)
    else:
        cost += keyboard.distance(previous_key, current_key) * \
            _value(cfg, "KEY_TRAVEL_MS_PER_UNIT", 9)
        if previous_key is not None and current_key.hand != "T":
            if previous_key.hand == current_key.hand:
                if previous_key.finger == current_key.finger:
                    cost += _value(cfg, "SAME_FINGER_PENALTY_MS", 20)
                else:
                    cost += _value(cfg, "SAME_HAND_PENALTY_MS", 6)
            elif previous_key.hand != "T":
                cost -= _value(cfg, "ALT_HAND_BONUS_MS", 4)

    if current_key.row == 0.0 and current != "\b":
        cost += _value(cfg, "NUMBER_ROW_PENALTY_MS", 20)
    if current_key.shift:
        cost += _value(cfg, "SHIFT_PENALTY_MS", 12)
    if previous is not None and previous in ",.;:!?)]}":
        # The pause comes after punctuation, so it belongs to the transition
        # into the following key.
        cost += _value(cfg, "PUNCTUATION_PAUSE_MS", 35)

    return cost * strength


class Ergonomics:
    """Stateful timing model: word rhythm, repeated words and fatigue."""

    def __init__(self, layout=None, rng=None):
        self.layout = keyboard.canonical_layout(layout or effective_layout())
        self._random = random if rng is None else rng
        self._word_speed = 1.0
        self._fatigue = 1.0
        self._words = 0
        self._last_word = None
        # Running average of the extra hand-travel cost. Subtracting it from
        # the WPM delay keeps the target speed honest across different text.
        self._bias_ms = _DEFAULT_ERGONOMIC_BIAS_MS * max(0.0, _strength(config.cfg))

    def begin_word(self, word):
        cfg = config.cfg
        variation = max(0.0, _value(cfg, "WORD_SPEED_VARIATION_PERCENT", 10)) / 100.0
        self._word_speed = self._random.uniform(1.0 - variation, 1.0 + variation)

        repeat = max(0.0, _value(cfg, "REPEAT_WORD_BONUS_PERCENT", 10)) / 100.0
        if word and word == self._last_word and repeat:
            self._word_speed *= max(0.5, 1.0 - repeat)

        self._words += 1
        per_1000 = max(0.0, _value(cfg, "FATIGUE_PERCENT_PER_1000_WORDS", 4))
        cap = max(0.0, _value(cfg, "FATIGUE_MAX_PERCENT", 20)) / 100.0
        self._fatigue = 1.0 + min(cap, (self._words / 1000.0) * per_1000 / 100.0)

    def end_word(self, word):
        if word:
            self._last_word = word

    def delay(self, previous, current, position=1, word_length=1, jitter=True,
              learn=True):
        """Delay before pressing `current`; ``None`` means "use legacy timing"."""
        cfg = config.cfg
        if not getattr(cfg, "ERGONOMICS_ENABLED", True):
            return None

        strength = _strength(cfg)
        target = base_delay_ms(cfg)
        planning = min(25.0, max(1, int(word_length)) * 3.0) if position == 1 else 0.0
        within_word = min(10.0, max(1, int(position)) * 1.0)
        speed = 1.0 + (self._word_speed - 1.0) * strength
        fatigue = 1.0 + (self._fatigue - 1.0) * strength

        deviation = (planning + within_word) * strength + \
            pair_cost(previous, current, self.layout, cfg)
        bias = self._bias_ms if strength > 0 else 0.0
        base = max(_MIN_KEY_DELAY_MS, target - bias)
        rate = speed * fatigue
        if jitter:
            rate *= self._random.uniform(0.88, 1.12)

        delay = (base + deviation) * rate
        if learn and strength > 0:
            self._bias_ms += _BIAS_ALPHA * (deviation - self._bias_ms)
        return int(round(max(_MIN_KEY_DELAY_MS,
                             min(_MAX_KEY_DELAY_MS, delay))))

    def estimate(self, previous, current):
        """Deterministic delay for the settings preview (no jitter/variation)."""
        return self.delay(previous, current, position=2, word_length=6,
                          jitter=False, learn=False)
