"""Persistent typing queue: ordered sessions, each with ordered files.

A queue lives inside the uploaded workspace as ``.typer_queue.json`` so it
survives server restarts together with the files it refers to. Runtime fields
(status/progress/timings) are kept in the same file and are preserved when the
user edits the queue in the web UI.

Each file may also be split into equal estimated-typing-time segments. Every
boundary between segments carries its own random break range.
"""

import copy
import json
import os
import threading
import time
import uuid
from pathlib import Path

QUEUE_FILENAME = ".typer_queue.json"
VERSION = 1

MAX_MS = 24 * 60 * 60 * 1000

DEFAULT_FILE_PAUSE_MIN_MS = 15_000
DEFAULT_FILE_PAUSE_MAX_MS = 45_000
DEFAULT_SESSION_BREAK_MIN_MS = 4 * 60_000
DEFAULT_SESSION_BREAK_MAX_MS = 7 * 60_000
DEFAULT_SEGMENT_BREAK_MIN_MS = 4 * 60_000
DEFAULT_SEGMENT_BREAK_MAX_MS = 7 * 60_000
MAX_SEGMENTS = 50

STATUSES = {"pending", "typing", "paused", "done", "skipped", "error"}

_lock = threading.RLock()


def new_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _as_int(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _clamp_ms(value, default: int) -> int:
    number = _as_int(value, default)
    return max(0, min(MAX_MS, number))


def _pair(low, high, default_low: int, default_high: int):
    low_ms = _clamp_ms(low, default_low)
    high_ms = _clamp_ms(high, default_high)
    if low_ms > high_ms:
        low_ms, high_ms = high_ms, low_ms
    return low_ms, high_ms


def _clean_path(value) -> str:
    return str(value or "").replace("\\", "/").strip().strip("/")


def _clean_segment_count(value) -> int:
    return max(1, min(MAX_SEGMENTS, _as_int(value, 1)))


def _clean_segment_breaks(raw_breaks, segment_count: int) -> list:
    """Keep one break range per boundary between the file's segments."""
    breaks = raw_breaks if isinstance(raw_breaks, list) else []
    cleaned = []
    for index in range(max(0, segment_count - 1)):
        raw = breaks[index] if index < len(breaks) else {}
        raw = raw if isinstance(raw, dict) else {}
        low = raw.get("break_min_ms", raw.get("min_ms"))
        high = raw.get("break_max_ms", raw.get("max_ms"))
        low_ms, high_ms = _pair(
            low, high,
            DEFAULT_SEGMENT_BREAK_MIN_MS, DEFAULT_SEGMENT_BREAK_MAX_MS)
        cleaned.append({
            "break_min_ms": low_ms,
            "break_max_ms": high_ms,
        })
    return cleaned


def _clean_progress(value) -> dict:
    value = value if isinstance(value, dict) else {}
    return {
        "hash": str(value.get("hash") or ""),
        "index": max(0, _as_int(value.get("index"), 0)),
        "units": max(0, _as_int(value.get("units"), 0)),
    }


def empty_queue() -> dict:
    return {"version": VERSION, "sessions": []}


def normalize(payload) -> dict:
    """Validate a queue payload, dropping unknown keys and broken entries."""
    payload = payload if isinstance(payload, dict) else {}
    sessions = []

    raw_sessions = payload.get("sessions")
    if not isinstance(raw_sessions, list):
        raw_sessions = []

    for session_index, raw_session in enumerate(raw_sessions):
        if not isinstance(raw_session, dict):
            continue
        session_id = str(raw_session.get("id") or "").strip() or new_id("s")
        name = str(raw_session.get("name") or "").strip() or f"Session {session_index + 1}"
        break_low = raw_session.get("break_min_ms", raw_session.get("break_ms"))
        break_high = raw_session.get("break_max_ms", raw_session.get("break_ms"))
        break_min, break_max = _pair(
            break_low, break_high,
            DEFAULT_SESSION_BREAK_MIN_MS, DEFAULT_SESSION_BREAK_MAX_MS)

        files = []
        raw_files = raw_session.get("files")
        if not isinstance(raw_files, list):
            raw_files = []
        for raw_file in raw_files:
            if not isinstance(raw_file, dict):
                continue
            path = _clean_path(raw_file.get("path"))
            if not path:
                continue
            file_id = str(raw_file.get("id") or "").strip() or new_id("f")
            pause_low = raw_file.get("pause_min_ms", raw_file.get("pause_ms"))
            pause_high = raw_file.get("pause_max_ms", raw_file.get("pause_ms"))
            pause_min, pause_max = _pair(
                pause_low, pause_high,
                DEFAULT_FILE_PAUSE_MIN_MS, DEFAULT_FILE_PAUSE_MAX_MS)
            segment_count = _clean_segment_count(raw_file.get("segment_count"))
            segment_breaks = _clean_segment_breaks(
                raw_file.get("segment_breaks"), segment_count)
            status = str(raw_file.get("status") or "pending").strip().lower()
            if status not in STATUSES:
                status = "pending"
            files.append({
                "id": file_id,
                "path": path,
                "pause_min_ms": pause_min,
                "pause_max_ms": pause_max,
                "segment_count": segment_count,
                "segment_breaks": segment_breaks,
                "status": status,
                "progress": _clean_progress(raw_file.get("progress")),
                "actual_ms": max(0, _as_int(raw_file.get("actual_ms"), 0)),
                "skipped": max(0, _as_int(raw_file.get("skipped"), 0)),
            })

        sessions.append({
            "id": session_id,
            "name": name[:80],
            "break_min_ms": break_min,
            "break_max_ms": break_max,
            "files": files,
        })

    return {"version": VERSION, "sessions": sessions}


def merge_runtime(new: dict, current: dict) -> dict:
    """Keep progress/status of files that still exist (matched by id)."""
    current_files = {}
    for session in current.get("sessions", []):
        for entry in session.get("files", []):
            current_files[entry.get("id")] = entry

    for session in new.get("sessions", []):
        for entry in session.get("files", []):
            previous = current_files.get(entry.get("id"))
            if not previous:
                continue
            for key in ("status", "progress", "actual_ms", "skipped"):
                if key in previous:
                    entry[key] = copy.deepcopy(previous[key])
    return new


def file_count(queue: dict) -> int:
    return sum(len(session.get("files", [])) for session in queue.get("sessions", []))


def pending_entries(queue: dict, skip_done: bool = True) -> list:
    """Flat list of files with their session information for the scheduler."""
    sessions = []
    for session in queue.get("sessions", []):
        files = session.get("files", [])
        if not files:
            continue
        pending = [entry for entry in files
                   if not (skip_done and entry.get("status") == "done")]
        if not pending:
            continue
        sessions.append((session, files, pending))

    entries = []
    for session_index, (session, files, pending) in enumerate(sessions, start=1):
        positions = {id(entry): index + 1 for index, entry in enumerate(files)}
        for entry in pending:
            file_index = positions.get(id(entry), 0)
            entries.append({
                "session": session,
                "session_index": session_index,
                "session_total": len(sessions),
                "file": entry,
                "file_index": file_index,
                "file_total": len(files),
                "last_in_session": entry is pending[-1],
                "last_session": session_index == len(sessions),
            })
    return entries


class QueueStore:
    """Thread-safe JSON store for one workspace queue."""

    def __init__(self, path):
        self.path = Path(path)
        self.data = empty_queue()

    # ---- low level -----------------------------------------------------
    def _read_locked(self) -> dict:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                return normalize(json.load(handle))
        except (OSError, ValueError, TypeError):
            return empty_queue()

    def _write_locked(self, data: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(temp, self.path)

    # ---- public --------------------------------------------------------
    def load(self) -> dict:
        with _lock:
            self.data = self._read_locked()
            return self.snapshot()

    def snapshot(self) -> dict:
        with _lock:
            return copy.deepcopy(self.data)

    def save(self, payload=None, preserve_runtime: bool = True) -> dict:
        """Save ``payload``; runtime fields of existing files are kept."""
        with _lock:
            current = self._read_locked()
            new = normalize(self.data if payload is None else payload)
            if preserve_runtime:
                merge_runtime(new, current)
            new["version"] = VERSION
            self._write_locked(new)
            self.data = new
            return self.snapshot()

    def replace_session(self, session: dict) -> dict:
        data = self.snapshot()
        for index, current in enumerate(data["sessions"]):
            if current["id"] == session.get("id"):
                data["sessions"][index] = session
                return self.save(data)
        data["sessions"].append(session)
        return self.save(data)

    def add_session(self, name: str = "", break_min_ms=None, break_max_ms=None) -> dict:
        data = self.snapshot()
        data["sessions"].append({
            "id": new_id("s"),
            "name": name or f"Session {len(data['sessions']) + 1}",
            "break_min_ms": break_min_ms if break_min_ms is not None else DEFAULT_SESSION_BREAK_MIN_MS,
            "break_max_ms": break_max_ms if break_max_ms is not None else DEFAULT_SESSION_BREAK_MAX_MS,
            "files": [],
        })
        return self.save(data)

    def add_files(self, session_id: str, paths, pause_min_ms=None, pause_max_ms=None) -> dict:
        data = self.snapshot()
        for session in data["sessions"]:
            if session.get("id") != session_id:
                continue
            for path in paths:
                path = _clean_path(path)
                if not path:
                    continue
                session["files"].append({
                    "id": new_id("f"),
                    "path": path,
                    "pause_min_ms": pause_min_ms if pause_min_ms is not None else DEFAULT_FILE_PAUSE_MIN_MS,
                    "pause_max_ms": pause_max_ms if pause_max_ms is not None else DEFAULT_FILE_PAUSE_MAX_MS,
                    "segment_count": 1,
                    "segment_breaks": [],
                    "status": "pending",
                    "progress": {"hash": "", "index": 0, "units": 0},
                    "actual_ms": 0,
                    "skipped": 0,
                })
            break
        return self.save(data)

    # ---- runtime updates ----------------------------------------------
    def update_file(self, file_id: str, **fields) -> bool:
        with _lock:
            data = self._read_locked()
            for session in data["sessions"]:
                for entry in session["files"]:
                    if entry.get("id") != file_id:
                        continue
                    for key in ("status", "actual_ms", "skipped", "progress"):
                        if key in fields:
                            entry[key] = fields[key]
                    self._write_locked(data)
                    self.data = data
                    return True
        return False

    def set_status(self, file_id: str, status: str) -> bool:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        return self.update_file(file_id, status=status)

    def set_progress(self, file_id: str, digest: str, index: int, units: int) -> bool:
        return self.update_file(file_id, progress={
            "hash": str(digest or ""),
            "index": max(0, int(index)),
            "units": max(0, int(units)),
        })

    def set_actual(self, file_id: str, actual_ms: int) -> bool:
        return self.update_file(file_id, actual_ms=max(0, int(actual_ms)))

    def set_skipped(self, file_id: str, skipped: int) -> bool:
        return self.update_file(file_id, skipped=max(0, int(skipped)))

    def reset_runtime(self) -> dict:
        data = self.snapshot()
        for session in data["sessions"]:
            for entry in session["files"]:
                entry["status"] = "pending"
                entry["progress"] = {"hash": "", "index": 0, "units": 0}
                entry["actual_ms"] = 0
                entry["skipped"] = 0
        return self.save(data, preserve_runtime=False)

    def clear(self) -> dict:
        return self.save(empty_queue(), preserve_runtime=False)

    def exists(self) -> bool:
        return self.path.is_file()

    def summary(self) -> dict:
        data = self.snapshot()
        data["file_count"] = file_count(data)
        data["pending_count"] = len(pending_entries(data))
        data["updated_at"] = time.time()
        return data
