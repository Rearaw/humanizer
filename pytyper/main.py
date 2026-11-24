import argparse
import hashlib
import os
import random
import sys
import time

if __package__ in (None, ""):
    # Allow `python pytyper/main.py` as well as `python run_typer.py`.
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "pytyper"

try:
    import interception
except ModuleNotFoundError:
    sys.exit(
        f"The 'interception' package is not installed for {sys.executable}\n"
        "Install it for that interpreter with:\n"
        f'  "{sys.executable}" -m pip install interception-python'
    )

from . import config, devices, textsafe
from .mouse import MouseController
from .parser import CodeParser
from .source import SourceLoader
from .state import StateStore
from .typer import Typer


def simple_hash(src: str) -> str:
    return hashlib.sha256(src.encode("utf-8")).hexdigest()


def wait_before_start(seconds: float):
    remaining = seconds
    while remaining > 0:
        print(f"  typing starts in {remaining:.0f}s - focus the target window", flush=True)
        step = min(1.0, remaining)
        time.sleep(step)
        remaining -= step


def main() -> int:
    parser = argparse.ArgumentParser(description="ESP32 HID Code Typer - Python port")
    parser.add_argument("source", nargs="?",
                        help="path to the file to type (defaults to SOURCE_PATH in the config)")
    default_cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    parser.add_argument("--config", default=default_cfg, help="path to JSON config file")
    parser.add_argument("--state", default=".typer_state.json", help="path to state file")
    parser.add_argument("--start-delay", type=float, default=None,
                        help="seconds to wait before typing so the target window can be focused")
    parser.add_argument("--keyboard", type=int, default=None, help="keyboard device number (0-9)")
    parser.add_argument("--mouse", type=int, default=None, help="mouse device number (10-19)")
    parser.add_argument("--verify", action="store_true",
                        help="verify every typed line (needs an editor window, not a terminal)")
    args = parser.parse_args()

    config.load_config(args.config)
    cfg = config.cfg

    source_path = args.source or cfg.SOURCE_PATH
    if not source_path:
        parser.error(r"source file required: python run_typer.py path\to\file.py")
    if not os.path.isfile(source_path):
        print(f"Source file not found: {source_path}")
        return 1

    try:
        selection = devices.configure(keyboard=args.keyboard, mouse=args.mouse)
    except RuntimeError as e:
        print(e)
        print("Failed to capture input devices. Is the Interception driver installed?")
        return 1
    except Exception as e:
        print("Failed to capture input devices. Is the Interception driver installed?")
        print(e)
        return 1

    for warning in selection["warnings"]:
        print(f"Warning: {warning}.")
    keyboard = selection["keyboard"]
    mouse = selection["mouse"]
    if mouse is None:
        print("No mouse device found; mouse actions are disabled.")
        cfg.MOUSE_PROBABILITY_PERCENT = 0
    print(f"Using keyboard device {keyboard}, mouse device {mouse}.")

    try:
        raw = SourceLoader.load(source_path)
    except OSError as e:
        print(f"Failed to read {source_path}: {e}")
        return 1
    sanitized = textsafe.sanitize(
        raw, normalize=bool(getattr(cfg, "NORMALIZE_UNICODE", True)))
    src = sanitized.text
    if not src:
        print("No typeable source loaded (the file is empty or only has unsupported characters).")
        return 1
    if sanitized.skipped_total:
        print(f"Skipping {sanitized.skipped_total} unsupported character(s) "
              "(they cannot be pressed by the driver).")

    units = CodeParser.parse(src)

    h = simple_hash(src)
    state = StateStore(args.state)
    state.begin()

    idx = 0
    if state.get_hash() == h:
        idx = state.get_index()
        if idx >= len(units):
            idx = 0
            state.set_index(0)
            print("This file was already typed completely; starting from the top.")
        else:
            print(f"Resuming at unit {idx + 1}/{len(units)}.")
    else:
        state.set_hash(h)
        state.set_index(0)

    mouse_ctrl = MouseController()
    mouse_ctrl.begin()
    typer = Typer(mouse=mouse_ctrl, verify_lines=args.verify)

    random.seed()

    start_delay = cfg.START_DELAY_MS / 1000.0 if args.start_delay is None else args.start_delay
    try:
        if start_delay > 0:
            wait_before_start(start_delay)
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130

    try:
        for i in range(idx, len(units)):
            typer.type_unit(units[i])

            sz = CodeParser.size_of(units[i])
            pause = cfg.PAUSE_MIN_MS + int((sz / 60.0) * (cfg.PAUSE_MAX_MS - cfg.PAUSE_MIN_MS))
            if pause < cfg.PAUSE_MIN_MS:
                pause = cfg.PAUSE_MIN_MS
            if pause > cfg.PAUSE_MAX_MS:
                pause = cfg.PAUSE_MAX_MS
            pause += random.randint(-(pause // 5), (pause // 5) + 1)

            # first 40% of pause
            time.sleep(pause * 0.4 / 1000.0)
            mouse_ctrl.maybe_action()
            # remaining 60%
            time.sleep(pause * 0.6 / 1000.0)

            state.set_index(i + 1)

        typer.flush()
    except KeyboardInterrupt:
        print("\nStopped by user.")
        return 130

    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
