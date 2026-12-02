"""Background typing sessions controlled by the web interface.

A session can type one file (``start``) or work through a persistent queue of
sessions and files (``start_queue``). Both run in one background thread and
share the same live status dictionary.
"""

import hashlib
import os
import random
import threading
import time
from pathlib import Path

from . import config, estimator, textsafe, vscode
from . import queue as queue_module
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
    "words": 0,
    "skipped": 0,
    "last_skip": "",
    "mode": "single",
    # Queue progress
    "queue_session_index": 0,
    "queue_session_total": 0,
    "queue_session_name": "",
    "queue_file_index": 0,
    "queue_file_total": 0,
    "queue_file_name": "",
    "queue_file_status": "",
    "queue_file_lines": 0,
    "queue_file_lines_remaining": 0,
    "queue_segment_index": 0,
    "queue_segment_total": 0,
    "queue_lines_total": 0,
    "queue_lines_remaining": 0,
    "queue_estimate_seconds": 0,
    "queue_eta_seconds": 0,
    "pause_kind": "",
    "pause_remaining": 0,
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


def _fmt_duration(seconds) -> str:
    seconds = max(0, int(round(float(seconds or 0))))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _sanitize_source(source_path):
    """Read a file and return the part the driver can type plus its report."""
    raw = SourceLoader.load(str(source_path))
    normalize = bool(getattr(config.cfg, "NORMALIZE_UNICODE", True))
    return textsafe.sanitize(raw, normalize=normalize)


def _skip_summary(result):
    last = ""
    if result.skipped:
        last = next(iter(result.skipped))
    return result.skipped_total, last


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


def _wait_interval(seconds, kind, message_fn, on_tick=None):
    """Sleep with a live countdown; Pause freezes it and Stop aborts it."""
    remaining = max(0.0, float(seconds))
    last = time.monotonic()
    while remaining > 0:
        if is_stopped():
            raise _Stopped
        now = time.monotonic()
        if not is_paused():
            remaining -= now - last
        last = now
        shown = max(0, int(remaining + 0.999))
        paused = is_paused()
        _update(phase="paused" if paused else kind, paused=paused,
                pause_kind=kind, pause_remaining=shown,
                message=message_fn(shown))
        if on_tick is not None:
            on_tick(shown)
        time.sleep(0.2)
    _update(pause_kind="", pause_remaining=0)


def _focus_with_retry(target, timeout: float = 6.0, label: str = "") -> int:
    """Find the VS Code window, retrying after the configured wait."""
    hwnd = vscode.focus(target, timeout=timeout)
    if hwnd:
        return hwnd

    try:
        attempts = max(1, int(getattr(config.cfg, "VSCODE_RETRY_ATTEMPTS", 2) or 1))
    except (TypeError, ValueError):
        attempts = 1
    try:
        delay_seconds = max(
            0.0, float(getattr(config.cfg, "VSCODE_RETRY_DELAY_MS", 180000) or 0) / 1000.0)
    except (TypeError, ValueError):
        delay_seconds = 180.0

    text = f" for {label}" if label else ""
    for _attempt in range(1, attempts):
        if delay_seconds > 0:
            _wait_interval(
                delay_seconds, "window-retry",
                lambda shown, suffix=text: (
                    f"VS Code window{suffix} not found - retrying in "
                    f"{_fmt_duration(shown)}"))
        hwnd = vscode.focus(target, timeout=timeout)
        if hwnd:
            return hwnd
    return 0


def _unit_pause_ms(size: int) -> int:
    cfg = config.cfg
    pause_ms = cfg.PAUSE_MIN_MS + int(
        (size / 60.0) * (cfg.PAUSE_MAX_MS - cfg.PAUSE_MIN_MS))
    pause_ms = max(cfg.PAUSE_MIN_MS, min(cfg.PAUSE_MAX_MS, pause_ms))
    pause_ms += random.randint(-(pause_ms // 5), (pause_ms // 5) + 1)
    return pause_ms


def _type_units(typer, units, start_index, on_progress, end_index=None):
    """Type parser units and run the human block pause after each one."""
    if end_index is None:
        stop = len(units)
    else:
        stop = max(start_index, min(len(units), int(end_index)))
    for i in range(start_index, stop):
        if is_stopped():
            raise _Stopped
        wait_while_paused()
        if is_stopped():
            raise _Stopped

        typer.type_unit(units[i])
        if is_stopped():
            raise _Stopped

        # Save progress before the pause: stopping during a long block pause
        # must not retype the block that was already completed.
        on_progress(i + 1)

        pause_ms = _unit_pause_ms(CodeParser.size_of(units[i]))
        _sleep(pause_ms * 0.4 / 1000.0)
        wait_while_paused()
        if is_stopped():
            raise _Stopped
        if typer.mouse is not None:
            typer.mouse.maybe_action()
        _sleep(pause_ms * 0.6 / 1000.0)


def _reset_status(mode: str, message: str):
    _update(running=False, paused=False, phase="starting", current=0, total=0,
            percent=0, message=message, source="", target="",
            started_at=None, finished_at=None, error="", devices={},
            corrections=0, last_correction="", mistakes=0, last_mistake="",
            words=0, skipped=0, last_skip="", mode=mode,
            queue_session_index=0, queue_session_total=0, queue_session_name="",
            queue_file_index=0, queue_file_total=0, queue_file_name="",
            queue_file_status="", queue_file_lines=0,
            queue_file_lines_remaining=0, queue_segment_index=0,
            queue_segment_total=0, queue_lines_total=0,
            queue_lines_remaining=0, queue_estimate_seconds=0,
            queue_eta_seconds=0, pause_kind="", pause_remaining=0)


def _run(source_path, state_path, keyboard, mouse, start_delay_ms, focus_vscode, target_file):
    try:
        loaded = _sanitize_source(source_path)
        src = loaded.text
        if not src:
            raise ValueError("The source file is empty or only contains unsupported characters.")
        skipped_total, last_skip = _skip_summary(loaded)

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
                skipped=skipped_total, last_skip=last_skip, mode="single",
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
            name = Path(window_target).name or "this file"
            hwnd = _focus_with_retry(window_target, timeout=2.0, label=name)
            window_hwnd = hwnd or window_hwnd
            if not window_hwnd:
                raise RuntimeError(
                    "Could not find the VS Code window for "
                    f"{name} after retrying. "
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
            pause_ms = _unit_pause_ms(size)

            _sleep(pause_ms * 0.4 / 1000.0)
            wait_while_paused()
            if is_stopped():
                raise _Stopped
            mouse_ctrl.maybe_action()
            _sleep(pause_ms * 0.6 / 1000.0)

            store.set_index(i + 1)
            _update(current=i + 1, corrections=typer.corrections,
                    mistakes=typer.mistakes, words=typer.words,
                    skipped=skipped_total + typer.skips)

        typer.flush()
        _update(corrections=typer.corrections, mistakes=typer.mistakes,
                words=typer.words, skipped=skipped_total + typer.skips)

        _update(running=False, paused=False, phase="done", message="Done",
                finished_at=time.time(), percent=100)
    except _Stopped:
        _update(running=False, paused=False, phase="stopped", message="Stopped",
                finished_at=time.time())
    except Exception as exc:  # surfaced in the web UI
        _update(running=False, paused=False, phase="error", message=str(exc),
                error=str(exc), finished_at=time.time())


def _resolve_workspace(workspace_root, relative):
    if not workspace_root:
        return None
    root = Path(workspace_root).resolve()
    target = (root / str(relative or "").replace("\\", "/")).resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _typed_prefix(units, index):
    spaces = " " * max(0, int(getattr(config.cfg, "TAB_SPACES", 4)))
    return "".join(unit.replace("\t", spaces) for unit in units[:index])


def _mirror_matches(target, units, index):
    """True when the retype copy contains exactly what should be there."""
    try:
        actual = Path(target).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    expected = _typed_prefix(units, index)
    return actual.rstrip() == expected.rstrip()


def _pause_range(low, high):
    low = max(0, int(low or 0))
    high = max(0, int(high or 0))
    if high < low:
        low, high = high, low
    return low, high


def _segment_break_range(entry, index):
    breaks = entry.get("segment_breaks")
    item = breaks[index] if isinstance(breaks, list) and index < len(breaks) else {}
    item = item if isinstance(item, dict) else {}
    low = item.get("break_min_ms", item.get("min_ms"))
    high = item.get("break_max_ms", item.get("max_ms"))
    return _pause_range(
        low if low is not None else queue_module.DEFAULT_SEGMENT_BREAK_MIN_MS,
        high if high is not None else queue_module.DEFAULT_SEGMENT_BREAK_MAX_MS)


def _prepare_queue_entries(entries, estimates, workspace_root, store):
    """Drop missing/empty/untypeable files and recompute session boundaries.

    Skipped files must not receive a pause, and the session break has to move
    to the last file that can actually be typed. The sanitized text, parser
    units and digest are cached here so the scheduler does not read each file
    twice.
    """
    usable = []
    for info in entries:
        entry = info["file"]
        source = _resolve_workspace(workspace_root, entry.get("path"))
        loaded = None
        units = []
        text = ""
        if source is not None and source.is_file():
            try:
                if source.stat().st_size > 0:
                    loaded = _sanitize_source(source)
                    text = loaded.text
                    if text:
                        units = CodeParser.parse(text)
            except OSError:
                loaded = None

        if loaded is None or not units or not text:
            store.set_status(entry["id"], "skipped")
            if loaded is not None:
                store.set_skipped(entry["id"], loaded.skipped_total)
            continue

        info["source"] = source
        info["loaded"] = loaded
        info["text"] = text
        info["units"] = units
        info["unit_lines"] = [estimator.count_lines(unit) for unit in units]
        info["lines"] = sum(info["unit_lines"])
        info["digest"] = simple_hash(text)
        usable.append(info)

    if not usable:
        return []

    groups = {}
    order = []
    for info in usable:
        session_id = info["session"]["id"]
        if session_id not in groups:
            groups[session_id] = []
            order.append(session_id)
        groups[session_id].append(info)

    for session_index, session_id in enumerate(order, start=1):
        group = groups[session_id]
        session = group[0]["session"]
        for file_index, info in enumerate(group, start=1):
            entry = info["file"]
            estimate = estimates.setdefault(entry["id"], {})
            low, high = _pause_range(entry.get("pause_min_ms"), entry.get("pause_max_ms"))
            estimate["pause_seconds"] = 0.0 if file_index == len(group) else (low + high) / 2000.0
            estimate["break_seconds"] = 0.0
            info["session_index"] = session_index
            info["session_total"] = len(order)
            info["file_index"] = file_index
            info["file_total"] = len(group)
            info["last_in_session"] = file_index == len(group)
            info["last_session"] = session_index == len(order)

        if session_index < len(order):
            low, high = _pause_range(session.get("break_min_ms"),
                                     session.get("break_max_ms"))
            last_id = group[-1]["file"]["id"]
            estimates.setdefault(last_id, {})["break_seconds"] = (low + high) / 2000.0

        for info in group:
            estimate = estimates.setdefault(info["file"]["id"], {})
            estimate["total_seconds"] = (
                float(estimate.get("typing_seconds", 0) or 0)
                + float(estimate.get("pause_seconds", 0) or 0)
                + float(estimate.get("break_seconds", 0) or 0)
                + float(estimate.get("segment_seconds", 0) or 0)
            )

    return usable


def _run_queue(workspace_root, queue_path, keyboard, mouse, start_delay_ms, focus_vscode):
    store = queue_module.QueueStore(queue_path)
    store.load()
    current_file = {"id": None, "started": None}
    remaining = {"seconds": 0.0, "lines": 0}

    try:
        queue_data = store.snapshot()
        entries = queue_module.pending_entries(queue_data)
        if not entries:
            raise ValueError("The queue has no unfinished files.")

        from . import devices

        selection = devices.configure(keyboard=keyboard, mouse=mouse)
        _update(devices=selection)
        if selection["mouse"] is None:
            config.cfg.MOUSE_PROBABILITY_PERCENT = 0

        verify_estimate = bool(getattr(config.cfg, "VERIFY_TYPED_LINES", True)) \
            and vscode.status()["installed"]
        enriched = estimator.estimate_queue(
            queue_data, workspace_root, verify=verify_estimate)
        estimates = {}
        for session in enriched.get("sessions", []):
            for entry in session.get("files", []):
                estimate = entry.get("estimate") or {}
                estimates[entry.get("id")] = estimate

        entries = _prepare_queue_entries(entries, estimates, workspace_root, store)
        if not entries:
            raise ValueError("The queue has no usable files (empty or missing).")
        pending_seconds = sum(
            float(estimates.get(info["file"]["id"], {}).get("total_seconds", 0) or 0)
            for info in entries)
        remaining["seconds"] = pending_seconds
        remaining["lines"] = sum(
            int(estimates.get(info["file"]["id"], {}).get("lines_remaining", 0) or 0)
            for info in entries)
        total_lines = sum(
            int(estimates.get(info["file"]["id"], {}).get("lines", 0) or 0)
            for info in entries)

        from .mouse import MouseController
        from .typer import Typer

        mouse_ctrl = MouseController()
        mouse_ctrl.begin()

        _update(running=True, paused=False, phase="starting", started_at=time.time(),
                finished_at=None, error="", current=0, total=0, percent=0,
                mode="queue", queue_estimate_seconds=round(pending_seconds),
                queue_eta_seconds=round(pending_seconds),
                queue_file_total=len(entries),
                queue_lines_total=total_lines,
                queue_lines_remaining=remaining["lines"],
                queue_file_lines=0, queue_file_lines_remaining=0,
                message="Preparing the queue")

        first = True
        for info in entries:
            if is_stopped():
                raise _Stopped
            wait_while_paused()

            session = info["session"]
            entry = info["file"]
            file_id = entry["id"]
            relative = entry["path"]
            estimate = estimates.get(file_id) or {}
            typing_estimate = float(estimate.get("typing_seconds", 0) or 0)
            file_lines = int(estimate.get("lines") or info.get("lines") or 0)
            file_lines_remaining = int(
                estimate.get("lines_remaining", file_lines) or 0)
            file_lines_remaining = max(0, min(file_lines, file_lines_remaining))
            line_state = {"remaining": file_lines_remaining}
            file_started = time.monotonic()
            current_file = {"id": file_id, "started": file_started}

            _update(
                phase="starting", queue_session_index=info["session_index"],
                queue_session_total=info["session_total"],
                queue_session_name=session.get("name", ""),
                queue_file_index=info["file_index"],
                queue_file_total=info["file_total"],
                queue_file_name=relative, target=relative,
                queue_file_status="typing", current=0, total=0, percent=0,
                queue_segment_index=0, queue_segment_total=0,
                queue_file_lines=file_lines,
                queue_file_lines_remaining=file_lines_remaining,
                queue_lines_remaining=remaining["lines"],
                skipped=int(entry.get("skipped") or 0), last_skip="",
                message=f"Preparing {relative}")

            source = info.get("source") or _resolve_workspace(workspace_root, relative)
            reason = ""
            if source is None or not source.is_file():
                reason = "file not found"
            elif source.stat().st_size == 0:
                reason = "empty file"

            if reason:
                store.set_status(file_id, "skipped")
                store.set_skipped(file_id, int(entry.get("skipped") or 0))
                remaining["seconds"] = max(
                    0.0, remaining["seconds"] - float(estimate.get("total_seconds", 0) or 0))
                remaining["lines"] = max(0, remaining["lines"] - file_lines_remaining)
                _update(queue_eta_seconds=round(remaining["seconds"]),
                        queue_lines_remaining=remaining["lines"],
                        queue_file_lines_remaining=0,
                        queue_segment_index=0, queue_segment_total=0,
                        queue_file_status="skipped",
                        message=f"Skipped {relative}: {reason}.")
                _sleep(0.8)
                current_file = {"id": None, "started": None}
                continue

            loaded = info.get("loaded")
            if loaded is None:
                loaded = _sanitize_source(source)
            text = loaded.text
            skipped_total, last_skip = _skip_summary(loaded)
            if not text:
                store.set_status(file_id, "skipped")
                store.set_skipped(file_id, skipped_total)
                remaining["seconds"] = max(
                    0.0, remaining["seconds"] - float(estimate.get("total_seconds", 0) or 0))
                remaining["lines"] = max(0, remaining["lines"] - file_lines_remaining)
                _update(queue_eta_seconds=round(remaining["seconds"]),
                        queue_lines_remaining=remaining["lines"],
                        queue_file_lines_remaining=0,
                        queue_segment_index=0, queue_segment_total=0,
                        queue_file_status="skipped", skipped=skipped_total,
                        last_skip=last_skip,
                        message=f"Skipped {relative}: only unsupported characters.")
                _sleep(0.8)
                current_file = {"id": None, "started": None}
                continue

            units = info.get("units") or CodeParser.parse(text)
            digest = info.get("digest") or simple_hash(text)
            segment_ends = estimate.get("segment_ends") or []
            if not segment_ends:
                segment_ends = estimator.segment_ends(
                    [1.0] * len(units), entry.get("segment_count") or 1)
            segment_total = len(segment_ends)

            index = 0
            fresh = True
            progress = entry.get("progress") or {}
            if progress.get("hash") == digest:
                saved = max(0, int(progress.get("index") or 0))
                if saved >= len(units):
                    store.set_status(file_id, "done")
                    store.set_skipped(file_id, skipped_total)
                    remaining["seconds"] = max(
                        0.0, remaining["seconds"] - float(estimate.get("total_seconds", 0) or 0))
                    remaining["lines"] = max(0, remaining["lines"] - file_lines_remaining)
                    _update(queue_eta_seconds=round(remaining["seconds"]),
                            queue_lines_remaining=remaining["lines"],
                            queue_file_lines_remaining=0,
                            queue_segment_index=0, queue_segment_total=0,
                            queue_file_status="done", message=f"Skipped {relative}: already done.")
                    current_file = {"id": None, "started": None}
                    continue
                if saved > 0:
                    index = saved
                    fresh = False

            target = vscode.retype_file_for(source, workspace_root)
            expected = ""
            if not fresh:
                expected = _typed_prefix(units, index)
                if _mirror_matches(target, units, index):
                    # Rewrite the mirror as the exact expected prefix, removing
                    # any auto-indent or trailing whitespace left by the editor.
                    target.write_text(expected, encoding="utf-8")
                else:
                    # The mirror no longer matches the saved progress.
                    # Restarting the file is safer than typing into the wrong place.
                    fresh = True
                    index = 0
            if fresh:
                target.write_text("", encoding="utf-8")
                store.set_progress(file_id, digest, 0, len(units))
                if line_state["remaining"] < file_lines:
                    remaining["lines"] += file_lines - line_state["remaining"]
                    line_state["remaining"] = file_lines
                    file_lines_remaining = file_lines
                    _update(queue_lines_remaining=remaining["lines"],
                            queue_file_lines_remaining=file_lines)
            else:
                # Segments before the saved position are already behind us.
                # Remove their break estimates so the live ETA does not keep
                # time for breaks that will not run again.
                completed_segments = sum(1 for end in segment_ends if end <= index)
                for segment_number in range(
                        1, min(completed_segments, segment_total - 1) + 1):
                    low, high = _segment_break_range(entry, segment_number - 1)
                    remaining["seconds"] = max(
                        0.0, remaining["seconds"] - (low + high) / 2000.0)

            store.set_status(file_id, "typing")
            store.set_skipped(file_id, skipped_total)

            window_hwnd = 0
            if focus_vscode and vscode.status()["installed"]:
                try:
                    vscode.open_path(source, create_file=True,
                                     workspace_root=workspace_root, reuse=not first,
                                     schedule_focus=False)
                except Exception as exc:
                    raise RuntimeError(
                        f"Could not open {relative} in VS Code: {exc}") from exc

                if first:
                    delay_ms = config.cfg.START_DELAY_MS \
                        if start_delay_ms is None else start_delay_ms
                    _countdown(delay_ms / 1000.0)

                hwnd = _focus_with_retry(str(target), timeout=6.0, label=relative)
                if not hwnd:
                    raise RuntimeError(
                        f"Could not find the VS Code window for {relative} after retrying. "
                        "Open it once with 'Open in VS Code', then start the queue again.")
                window_hwnd = hwnd
                _update(phase="starting", message=f"Focusing {relative}")
                _sleep(0.8)
                vscode.apply_window_mode(
                    getattr(config.cfg, "VSCODE_WINDOW_MODE", "fullscreen"), str(target))
                _sleep(0.4)
            elif first:
                delay_ms = config.cfg.START_DELAY_MS if start_delay_ms is None else start_delay_ms
                _countdown(delay_ms / 1000.0)
            first = False

            verify = bool(getattr(config.cfg, "VERIFY_TYPED_LINES", True)) \
                and bool(window_hwnd)
            guard = (lambda handle=window_hwnd: vscode.is_foreground(handle)) \
                if verify else None
            typer = Typer(mouse=mouse_ctrl, verify_lines=verify, guard=guard,
                          on_correction=note_correction, on_mistake=note_mistake)

            if fresh:
                typer.goto_home()
            else:
                typer.goto_end()
                # If the saved prefix ends on a newline, the editor may have
                # auto-indented the blank line. Mark it so the next key replaces
                # that indentation with the source's own indentation.
                typer._line_start = expected.endswith("\n")
            _sleep(0.3)

            current_segment = next(
                (number for number, end in enumerate(segment_ends, start=1)
                 if index < end), segment_total or 1)
            _update(phase="typing", queue_file_status="typing",
                    current=index, total=len(units),
                    queue_segment_index=current_segment,
                    queue_segment_total=segment_total,
                    queue_eta_seconds=round(remaining["seconds"]
                                            - typing_estimate * (index / max(1, len(units)))),
                    queue_file_lines_remaining=line_state["remaining"],
                    queue_lines_remaining=remaining["lines"],
                    message=(f"Typing {relative} (segment {current_segment}/{segment_total})"
                             if segment_total > 1 else f"Typing {relative}"))

            def on_progress(done, _id=file_id, _digest=digest, _units=len(units),
                            _typer=typer, _typing=typing_estimate, _loaded=loaded,
                            _unit_lines=info.get("unit_lines") or [],
                            _file_lines=file_lines, _line_state=line_state):
                ratio = done / float(max(1, _units))
                store.set_progress(_id, _digest, done, _units)
                done_units = max(0, min(len(_unit_lines), int(done or 0)))
                file_left = max(0, _file_lines - sum(_unit_lines[:done_units]))
                delta = _line_state["remaining"] - file_left
                if delta > 0:
                    remaining["lines"] = max(0, remaining["lines"] - delta)
                _line_state["remaining"] = file_left
                total_skips = _loaded.skipped_total + _typer.skips
                last_skip = next(iter(_loaded.skipped), "") or _typer.last_skip
                _update(current=done, corrections=_typer.corrections,
                        mistakes=_typer.mistakes, words=_typer.words,
                        skipped=total_skips, last_skip=last_skip,
                        queue_file_lines_remaining=file_left,
                        queue_lines_remaining=remaining["lines"],
                        queue_eta_seconds=round(
                            max(0.0, remaining["seconds"] - _typing * ratio)))

            segment_cursor = index
            for segment_number, segment_end in enumerate(segment_ends, start=1):
                if is_stopped():
                    raise _Stopped
                if segment_cursor >= segment_end:
                    continue

                _update(queue_segment_index=segment_number,
                        queue_segment_total=segment_total,
                        message=(f"Typing {relative} "
                                 f"(segment {segment_number}/{segment_total})"
                                 if segment_total > 1 else f"Typing {relative}"))
                _type_units(typer, units, segment_cursor, on_progress,
                            end_index=segment_end)
                segment_cursor = segment_end

                if segment_end < len(units):
                    low, high = _segment_break_range(entry, segment_number - 1)
                    chosen_ms = random.randint(low, high)
                    pause_estimate = (low + high) / 2000.0
                    base = max(0.0, remaining["seconds"] - pause_estimate)
                    label = (f"Segment {segment_number}/{segment_total} break "
                             f"after {relative}")
                    _wait_interval(
                        chosen_ms / 1000.0, "segment-break",
                        lambda shown, text=label: (
                            f"{text} - next segment in {_fmt_duration(shown)} "
                            f"(break {_fmt_duration(low / 1000)}-"
                            f"{_fmt_duration(high / 1000)})"),
                        on_tick=lambda shown: _update(
                            queue_eta_seconds=round(base + shown)))
                    remaining["seconds"] = max(
                        0.0, remaining["seconds"] - pause_estimate)
                    _update(phase="typing",
                            queue_eta_seconds=round(remaining["seconds"]),
                            message=(f"Typing {relative} "
                                     f"(segment {segment_number + 1}/{segment_total})"
                                     if segment_number < segment_total
                                     else f"Typing {relative}"))

            if is_stopped():
                raise _Stopped
            typer.flush()
            if is_stopped():
                raise _Stopped

            actual_ms = int((time.monotonic() - file_started) * 1000)
            total_skips = skipped_total + typer.skips
            store.set_progress(file_id, digest, len(units), len(units))
            store.set_status(file_id, "done")
            store.set_actual(file_id, actual_ms)
            store.set_skipped(file_id, total_skips)
            current_file = {"id": None, "started": None}
            remaining["seconds"] = max(0.0, remaining["seconds"] - typing_estimate)
            remaining["lines"] = max(0, remaining["lines"] - line_state["remaining"])
            line_state["remaining"] = 0
            _update(current=len(units), total=len(units), corrections=typer.corrections,
                    mistakes=typer.mistakes, words=typer.words,
                    skipped=total_skips, queue_file_status="done",
                    queue_segment_index=segment_total,
                    queue_segment_total=segment_total,
                    queue_file_lines_remaining=0,
                    queue_lines_remaining=remaining["lines"],
                    queue_eta_seconds=round(remaining["seconds"]),
                    message=f"Finished {relative}")

            if not info["last_in_session"]:
                low, high = _pause_range(entry.get("pause_min_ms"),
                                         entry.get("pause_max_ms"))
                chosen_ms = random.randint(low, high)
                pause_estimate = float(estimate.get("pause_seconds", 0) or 0)
                base = max(0.0, remaining["seconds"] - pause_estimate)
                label = f"File pause after {relative}"
                _wait_interval(
                    chosen_ms / 1000.0, "file-pause",
                    lambda shown, text=label: (
                        f"{text} - next file in {_fmt_duration(shown)} "
                        f"(pause {_fmt_duration(low / 1000)}-{_fmt_duration(high / 1000)})"),
                    on_tick=lambda shown: _update(
                        queue_eta_seconds=round(base + shown)))
                remaining["seconds"] = max(0.0, remaining["seconds"] - pause_estimate)
                _update(queue_eta_seconds=round(remaining["seconds"]))
            elif not info["last_session"]:
                low, high = _pause_range(session.get("break_min_ms"),
                                         session.get("break_max_ms"))
                chosen_ms = random.randint(low, high)
                pause_estimate = float(estimate.get("break_seconds", 0) or 0)
                base = max(0.0, remaining["seconds"] - pause_estimate)
                label = f"Session break after {session.get('name', 'session')}"
                _wait_interval(
                    chosen_ms / 1000.0, "session-break",
                    lambda shown, text=label: (
                        f"{text} - next session in {_fmt_duration(shown)} "
                        f"(break {_fmt_duration(low / 1000)}-{_fmt_duration(high / 1000)})"),
                    on_tick=lambda shown: _update(
                        queue_eta_seconds=round(base + shown)))
                remaining["seconds"] = max(0.0, remaining["seconds"] - pause_estimate)
                _update(queue_eta_seconds=round(remaining["seconds"]))

        _update(running=False, paused=False, phase="done", message="Queue complete",
                finished_at=time.time(), percent=100, queue_file_status="done",
                queue_eta_seconds=0, queue_lines_remaining=0,
                queue_file_lines_remaining=0, pause_kind="", pause_remaining=0)
    except _Stopped:
        if current_file.get("id"):
            store.set_status(current_file["id"], "pending")
        _update(running=False, paused=False, phase="stopped", message="Stopped",
                finished_at=time.time(), pause_kind="", pause_remaining=0)
    except Exception as exc:  # surfaced in the web UI
        if current_file.get("id"):
            store.set_status(current_file["id"], "error")
        _update(running=False, paused=False, phase="error", message=str(exc),
                error=str(exc), finished_at=time.time(),
                pause_kind="", pause_remaining=0)


def start(source_path, state_path=".typer_state.json", keyboard=None, mouse=None,
          start_delay_ms=None, focus_vscode=False, target_file=""):
    """Start a single-file typing session. Returns (ok, error message)."""
    global _thread
    if not source_path or not os.path.isfile(source_path):
        return False, "Source file not found."
    if _thread is not None and _thread.is_alive():
        return False, "A typing session is already running."

    _stopped.clear()
    _paused.clear()
    _reset_status("single", "Starting")
    _update(source=source_path, target=target_file or "")

    _thread = threading.Thread(
        target=_run,
        args=(source_path, state_path, keyboard, mouse, start_delay_ms,
              focus_vscode, target_file),
        daemon=True,
        name="pytyper-session",
    )
    _thread.start()
    return True, ""


def start_queue(workspace_root, queue_path, keyboard=None, mouse=None,
                start_delay_ms=None, focus_vscode=False):
    """Start the persistent queue. Returns (ok, error message)."""
    global _thread
    if not workspace_root or not os.path.isdir(workspace_root):
        return False, "Upload a workspace first."
    if not os.path.isfile(queue_path):
        return False, "The queue is empty."
    if _thread is not None and _thread.is_alive():
        return False, "A typing session is already running."

    store = queue_module.QueueStore(queue_path)
    store.load()
    entries = queue_module.pending_entries(store.snapshot())
    if not entries:
        return False, "The queue has no unfinished files."

    _stopped.clear()
    _paused.clear()
    _reset_status("queue", "Starting the queue")

    _thread = threading.Thread(
        target=_run_queue,
        args=(workspace_root, queue_path, keyboard, mouse, start_delay_ms,
              focus_vscode),
        daemon=True,
        name="pytyper-queue",
    )
    _thread.start()
    return True, ""
