"""Background typing session controlled by the web interface."""

import hashlib
import os
import random
import threading
import time
from pathlib import Path

from . import config, vscode
from .parser import CodeParser
from .source import SourceLoader
from .state import StateStore

_paused = threading.Event()
_stopped = threading.Event()
_thread = None
_lock = threading.Lock()

status = {
    "running": False,
    "paused": False,
    "phase": "idle",
    "current": 0,
    "total": 0,
    "percent": 0,
    "message": "Ready",
    "source": "",
    "target": "",
    "started_at": None,
    "finished_at": None,
    "error": "",
    "devices": {},
    "corrections": 0,
    "last_correction": "",
    "mistakes": 0,
    "last_mistake": "",
}


class _Stopped(Exception):
    pass


def _update(**values):
    with _lock:
        status.update(values)
        if "total" in values or "current" in values:
            total = status.get("total") or 0
            current = status.get("current") or 0
            status["percent"] = int(round(current * 100 / total)) if total else 0


def snapshot():
    with _lock:
        return dict(status)


def is_paused():
    return _paused.is_set()


def is_stopped():
    return _stopped.is_set()


def wait_while_paused():
    while _paused.is_set() and not _stopped.is_set():
        time.sleep(0.2)


def pause():
    _paused.set()
    _update(paused=True, phase="paused", message="Paused")


def resume():
    _paused.clear()
    _update(paused=False, phase="typing", message="Typing")


def stop():
    _stopped.set()
    _paused.clear()
    _update(running=False, paused=False, phase="stopped", message="Stopped")


def simple_hash(src):
    return hashlib.sha256(src.encode("utf-8")).hexdigest()


def note_correction(expected, actual):
    """Called by the Typer whenever a typed line had to be fixed."""
    with _lock:
        status["corrections"] = int(status.get("corrections") or 0) + 1
        status["last_correction"] = f"fixed line: wanted {expected!r}, found {actual!r}"
        if status.get("phase") == "typing":
            status["message"] = "Typing (fixed an auto-completed line)"


def note_mistake(word, wrong):
    """Called by the Typer whenever a word was mistyped and then corrected."""
    with _lock:
        status["mistakes"] = int(status.get("mistakes") or 0) + 1
        status["last_mistake"] = f"typed {wrong!r}, corrected to {word!r}"
        if status.get("phase") == "typing":
            status["message"] = "Typing (fixing a typo)"


def _countdown(seconds):
    remaining = max(0.0, seconds)
    last = time.monotonic()
    while remaining > 0:
        if is_stopped():
            raise _Stopped
        now = time.monotonic()
        if not is_paused():
            remaining -= now - last
        last = now
        shown = max(0, int(remaining + 0.999))
        _update(phase="starting",
                message=f"Typing starts in {shown}s - switch to the target window")
        time.sleep(0.2)


def _sleep(seconds):
    end = time.monotonic() + seconds
    while True:
        if is_stopped():
            raise _Stopped
        wait_while_paused()
        if is_stopped():
            raise _Stopped
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.1, left))


def _run(source_path, state_path, keyboard, mouse, start_delay_ms, focus_vscode, target_file):
    try:
        src = SourceLoader.load(source_path)
        if not src:
            raise ValueError("The source file is empty.")

        units = CodeParser.parse(src)
        digest = simple_hash(src)
        store = StateStore(state_path)
        store.begin()

        index = 0
        if store.get_hash() == digest:
            index = store.get_index()
            if index >= len(units):
                index = 0
                store.set_index(0)
        else:
            store.set_hash(digest)
            store.set_index(0)

        _update(running=True, paused=False, phase="starting", current=index,
                total=len(units), source=source_path, target=target_file or "",
                started_at=time.time(), finished_at=None, error="",
                message=f"Preparing {len(units)} block(s)")

        from . import devices

        selection = devices.configure(keyboard=keyboard, mouse=mouse)
        _update(devices=selection)
        if selection["mouse"] is None:
            config.cfg.MOUSE_PROBABILITY_PERCENT = 0

        window_target = target_file or ""
        window_hwnd = 0
        if focus_vscode and vscode.status()["installed"]:
            hwnd = vscode.focus(window_target, timeout=1.0)
            if not hwnd and target_file and Path(target_file).is_file():
                try:
                    vscode.open_path(Path(target_file), create_file=False)
                except Exception:
                    pass
                hwnd = vscode.focus(window_target, timeout=6.0)
            window_hwnd = hwnd or 0

        delay_ms = config.cfg.START_DELAY_MS if start_delay_ms is None else start_delay_ms
        _countdown(delay_ms / 1000.0)

        if focus_vscode and vscode.status()["installed"]:
            hwnd = vscode.focus(window_target, timeout=2.0)
            window_hwnd = hwnd or window_hwnd
            if not window_hwnd:
                raise RuntimeError(
                    "Could not find the VS Code window for "
                    f"{Path(window_target).name or 'this file'}. "
                    "Use 'Open in VS Code' first, then start typing again.")
            if hwnd:
                time.sleep(0.5)
                vscode.apply_window_mode(
                    getattr(config.cfg, "VSCODE_WINDOW_MODE", "fullscreen"), window_target)
                time.sleep(0.4)

        from .mouse import MouseController
        from .typer import Typer

        mouse_ctrl = MouseController()
        mouse_ctrl.begin()
        verify = bool(getattr(config.cfg, "VERIFY_TYPED_LINES", True)) and bool(window_hwnd)
        guard = (lambda: vscode.is_foreground(window_hwnd)) if verify else None
        typer = Typer(mouse=mouse_ctrl, verify_lines=verify, guard=guard,
                      on_correction=note_correction, on_mistake=note_mistake)

        _update(phase="typing", message="Typing")

        for i in range(index, len(units)):
            if is_stopped():
                raise _Stopped
            wait_while_paused()

            typer.type_unit(units[i])
            if is_stopped():
                raise _Stopped

            size = CodeParser.size_of(units[i])
            cfg = config.cfg
            pause_ms = cfg.PAUSE_MIN_MS + int(
                (size / 60.0) * (cfg.PAUSE_MAX_MS - cfg.PAUSE_MIN_MS))
            pause_ms = max(cfg.PAUSE_MIN_MS, min(cfg.PAUSE_MAX_MS, pause_ms))
            pause_ms += random.randint(-(pause_ms // 5), (pause_ms // 5) + 1)

            _sleep(pause_ms * 0.4 / 1000.0)
            wait_while_paused()
            if is_stopped():
                raise _Stopped
            mouse_ctrl.maybe_action()
            _sleep(pause_ms * 0.6 / 1000.0)

            store.set_index(i + 1)
            _update(current=i + 1, corrections=typer.corrections, mistakes=typer.mistakes)

        typer.flush()
        _update(corrections=typer.corrections, mistakes=typer.mistakes)

        _update(running=False, paused=False, phase="done", message="Done",
                finished_at=time.time(), percent=100)
    except _Stopped:
        _update(running=False, paused=False, phase="stopped", message="Stopped",
                finished_at=time.time())
    except Exception as exc:  # surfaced in the web UI
        _update(running=False, paused=False, phase="error", message=str(exc),
                error=str(exc), finished_at=time.time())


def start(source_path, state_path=".typer_state.json", keyboard=None, mouse=None,
          start_delay_ms=None, focus_vscode=False, target_file=""):
    """Start a typing session. Returns (ok, error message)."""
    global _thread
    if not source_path or not os.path.isfile(source_path):
        return False, "Source file not found."
    if _thread is not None and _thread.is_alive():
        return False, "A typing session is already running."

    _stopped.clear()
    _paused.clear()
    _update(running=False, paused=False, phase="starting", current=0, total=0,
            percent=0, message="Starting", source=source_path, target=target_file or "",
            started_at=None, finished_at=None, error="", devices={},
            corrections=0, last_correction="", mistakes=0, last_mistake="")

    _thread = threading.Thread(
        target=_run,
        args=(source_path, state_path, keyboard, mouse, start_delay_ms,
              focus_vscode, target_file),
        daemon=True,
        name="pytyper-session",
    )
    _thread.start()
    return True, ""
