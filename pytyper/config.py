import json
import os
from dataclasses import asdict, dataclass, fields


@dataclass
class Config:
    BASE_CHAR_DELAY_MS: int = 65
    MIN_CHAR_DELAY_MS: int = 30
    MAX_CHAR_DELAY_MS: int = 180
    THINK_PAUSE_MIN_MS: int = 250
    THINK_PAUSE_MAX_MS: int = 1100
    THINK_EVERY_MIN_WORDS: int = 4
    THINK_EVERY_MAX_WORDS: int = 10
    TAB_SPACES: int = 4
    PAUSE_MIN_MS: int = 6000
    PAUSE_MAX_MS: int = 45000
    MOUSE_PROBABILITY_PERCENT: int = 25
    MOUSE_MOVE_DURATION_MS: int = 450
    MOUSE_CURVE_POINTS: int = 45
    MOUSE_CURVE_KNOTS: int = 2
    MOUSE_MAX_STEP_PX: int = 6
    THINK_SCROLL_PROBABILITY_PERCENT: int = 20
    VERIFY_TYPED_LINES: bool = True
    VERIFY_RETRY_EXTRA_MS: int = 100
    VERIFY_MAX_RETRIES: int = 2
    DRUNKEN_ENABLED: bool = True
    KEYBOARD_LAYOUT: str = "dvorak"
    DRUNKEN_LEVEL: str = "medium"
    DRUNKEN_LONG_WORD_BOOST_PERCENT: int = 50
    DRUNKEN_LONG_WORD_MIN: int = 6
    DRUNKEN_MISTAKE_SUBSTITUTE: bool = True
    DRUNKEN_MISTAKE_OMIT: bool = True
    DRUNKEN_MISTAKE_DOUBLE: bool = True
    DRUNKEN_PAUSE_MS: int = 350
    DRUNKEN_RETYPE_EXTRA_MS: int = 45
    UNIT_FALLBACK_LINES: int = 20
    SOURCE_PATH: str = ""
    START_DELAY_MS: int = 5000
    VSCODE_WINDOW_MODE: str = "fullscreen"


cfg = Config()
loaded_path = ""


def load_config(path: str) -> Config:
    global cfg, loaded_path
    c = Config()
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for fld in fields(Config):
            if fld.name in data:
                current = getattr(c, fld.name)
                value = data[fld.name]
                try:
                    if isinstance(current, bool):
                        if isinstance(value, str):
                            value = value.strip().lower() in ("1", "true", "yes", "on")
                        else:
                            value = bool(value)
                    else:
                        value = type(current)(value)
                    setattr(c, fld.name, value)
                except (TypeError, ValueError):
                    pass
        loaded_path = os.path.abspath(path)
    cfg = c
    return c


def save_config(path: str = "") -> bool:
    global loaded_path
    target = path or loaded_path
    if not target:
        return False
    with open(target, "w", encoding="utf-8") as f:
        json.dump(asdict(cfg), f, indent=2)
        f.write("\n")
    loaded_path = os.path.abspath(target)
    return True
