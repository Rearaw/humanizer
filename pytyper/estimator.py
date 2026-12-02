"""Deterministic typing-time estimates for files, sessions and whole queues.

The estimate uses the same timing ingredients as the real typer (ergonomic
character delays, thinking pauses, block pauses, typo corrections and line
verification) but with a "mean" random source: every random choice is replaced
by its average. The result is a stable number that can be shown before a run
and refreshed whenever the queue or the settings change.
"""

# Keep annotations lazy so the built-in ``list[int]`` form below still imports
# on Python 3.8, which the rest of the project supports.
from __future__ import annotations

import copy
import dataclasses
import hashlib
import threading
from bisect import bisect_left
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config, ergonomics, queue as queue_module, textsafe
from .drunken import DrunkenTypist
from .ergonomics import Ergonomics
from .parser import CodeParser

# A verified line costs: settle, select, copy, poll the clipboard and restore
# the caret. Measured average is around 120 ms on a normal desktop.
VERIFY_ESTIMATE_MS = 120.0


class MeanRandom:
    """Random source whose every choice is the expected value."""

    def uniform(self, low, high):
        return (low + high) / 2.0

    def random(self):
        return 0.5

    def choice(self, values):
        return values[len(values) // 2] if values else None

    def choices(self, population, weights=None, k=1):
        result = [population[0] if population else None]
        return (result * k)[:k]


def count_lines(text: str) -> int:
    """Line count that treats a final newline as a terminator, not a new line."""
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


@dataclass
class TextEstimate:
    seconds: float = 0.0
    typing_seconds: float = 0.0
    thinking_seconds: float = 0.0
    block_pause_seconds: float = 0.0
    verify_seconds: float = 0.0
    drunken_seconds: float = 0.0
    characters: int = 0
    words: int = 0
    lines: int = 0
    units: int = 0
    skipped: int = 0
    normalized: int = 0
    target_wpm: float = 0.0
    typing_wpm: float = 0.0
    effective_wpm: float = 0.0
    # Internal helpers for mapping saved block progress back to lines and for
    # splitting a file into equal typing-time segments. They are deliberately
    # left out of the public breakdown.
    unit_lines: list[int] = field(default_factory=list)
    unit_typing_seconds: list[float] = field(default_factory=list)
    digest: str = ""

    def as_dict(self) -> dict:
        data = asdict(self)
        data.pop("unit_lines", None)
        data.pop("unit_typing_seconds", None)
        data.pop("digest", None)
        for key, value in data.items():
            if key.endswith("_seconds") or key == "seconds":
                data[key] = round(max(0.0, value), 3)
            elif key.endswith("_wpm"):
                data[key] = round(max(0.0, value), 1)
        return data


def _value(cfg, name, default):
    try:
        return float(getattr(cfg, name, default))
    except (TypeError, ValueError):
        return float(default)


def _unit_pause_ms(size: int, cfg) -> float:
    low = _value(cfg, "PAUSE_MIN_MS", 6000)
    high = _value(cfg, "PAUSE_MAX_MS", 45000)
    if high < low:
        low, high = high, low
    pause = low + (max(0, int(size)) / 60.0) * (high - low)
    return max(low, min(high, pause))


def _think_seconds(words: int, cfg) -> float:
    if words <= 0:
        return 0.0
    low = _value(cfg, "THINK_PAUSE_MIN_MS", 250)
    high = _value(cfg, "THINK_PAUSE_MAX_MS", 1100)
    if high < low:
        low, high = high, low
    every_low = max(1.0, _value(cfg, "THINK_EVERY_MIN_WORDS", 4))
    every_high = max(1.0, _value(cfg, "THINK_EVERY_MAX_WORDS", 10))
    if every_high < every_low:
        every_low, every_high = every_high, every_low
    interval = (every_low + every_high) / 2.0
    return words * ((low + high) / 2.0) / interval / 1000.0


def _legacy_delay(position: int, cfg) -> float:
    """The flat WPM rhythm used when ergonomic timing is disabled."""
    return max(10.0, ergonomics.base_delay_ms(cfg))


def estimate_text(text: str, cfg=None, layout=None, verify: bool = False,
                  normalize: bool = None) -> TextEstimate:
    """Estimate how long ``text`` takes with the current settings."""
    cfg = cfg or config.cfg
    if normalize is None:
        normalize = bool(getattr(cfg, "NORMALIZE_UNICODE", True))
    sanitized = textsafe.sanitize(text or "", normalize=normalize)
    clean = sanitized.text
    result = TextEstimate(skipped=sanitized.skipped_total,
                          normalized=sanitized.normalized_total,
                          target_wpm=max(1.0, _value(cfg, "TYPING_WPM", 60)))
    if not clean:
        return result

    result.digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    units = CodeParser.parse(clean)
    model = Ergonomics(layout=layout or ergonomics.effective_layout(cfg),
                       rng=MeanRandom())
    typist = DrunkenTypist(rng=MeanRandom()) \
        if bool(getattr(cfg, "DRUNKEN_ENABLED", True)) else None

    base_delay = max(1.0, ergonomics.base_delay_ms(cfg))
    retype_extra = max(0.0, _value(cfg, "DRUNKEN_RETYPE_EXTRA_MS", 45))
    notice = max(0.0, _value(cfg, "DRUNKEN_PAUSE_MS", 350))
    newline_delay = max(0.0, _value(cfg, "NEWLINE_DELAY_MS", 50))
    tab_spaces = max(0, int(getattr(cfg, "TAB_SPACES", 4)))

    typing_ms = 0.0
    words = 0
    keys = 0
    previous = None

    def char_delay(prev, char, position=1, word_length=1):
        delay = model.delay(prev, char, position, word_length)
        if delay is None:
            return _legacy_delay(position, cfg)
        return float(delay)

    for unit in units:
        unit_start_ms = typing_ms
        word = ""

        def flush_word():
            nonlocal typing_ms, words, keys, previous, word
            if not word:
                return
            current = word
            word = ""
            model.begin_word(current)
            for position, char in enumerate(current, start=1):
                typing_ms += char_delay(previous, char, position, len(current))
                previous = char
                keys += 1
            model.end_word(current)
            words += 1

            if typist is not None:
                chance = max(0.0, typist.chance(current))
                if chance:
                    average_key = model.estimate(previous, previous) or base_delay
                    # wrong word + backspaces + correct retype
                    extra_ms = notice + average_key * (2 * len(current)) + retype_extra * len(current)
                    result.drunken_seconds += chance * extra_ms / 1000.0

        for char in unit:
            if char in " \n\t":
                flush_word()
                if char == "\t":
                    for _ in range(tab_spaces):
                        typing_ms += char_delay(previous, " ", 1, 1)
                        previous = " "
                        keys += 1
                elif char == " ":
                    typing_ms += char_delay(previous, " ", 1, 1)
                    previous = " "
                    keys += 1
                else:
                    typing_ms += char_delay(previous, "\n", 1, 1)
                    typing_ms += newline_delay
                    previous = "\n"
                    keys += 1
            else:
                word += char
        flush_word()

        result.units += 1
        result.unit_lines.append(count_lines(unit))
        result.unit_typing_seconds.append(max(0.0, (typing_ms - unit_start_ms) / 1000.0))
        result.block_pause_seconds += _unit_pause_ms(CodeParser.size_of(unit), cfg) / 1000.0

    result.typing_seconds = typing_ms / 1000.0
    result.thinking_seconds = _think_seconds(words, cfg)
    result.characters = keys
    result.words = words
    result.lines = sum(result.unit_lines)
    if verify:
        non_empty = sum(1 for line in clean.split("\n") if line.strip())
        result.verify_seconds = non_empty * VERIFY_ESTIMATE_MS / 1000.0

    result.seconds = max(0.0, result.typing_seconds + result.thinking_seconds
                         + result.block_pause_seconds + result.verify_seconds
                         + result.drunken_seconds)
    if result.characters:
        words = result.characters / 5.0
        typed_seconds = result.typing_seconds + result.drunken_seconds
        if typed_seconds > 0:
            result.typing_wpm = words / (typed_seconds / 60.0)
        if result.seconds > 0:
            result.effective_wpm = words / (result.seconds / 60.0)
    return result


_cache = {}
_cache_lock = threading.Lock()
_CACHE_LIMIT = 512


def _settings_key(cfg) -> tuple:
    names = sorted(field.name for field in dataclasses.fields(type(cfg)))
    values = []
    for name in names:
        value = getattr(cfg, name, None)
        if isinstance(value, (str, int, float, bool)) or value is None:
            values.append((name, value))
        else:
            values.append((name, repr(value)))
    return tuple(values)


def _layout_key(cfg, layout):
    return str(layout or ergonomics.effective_layout(cfg))


def estimate_file(path, cfg=None, layout=None, verify: bool = False) -> TextEstimate:
    """Estimate one file, cached until its content or the settings change."""
    cfg = cfg or config.cfg
    path = Path(path)
    try:
        stat = path.stat()
    except OSError as exc:
        raise FileNotFoundError(str(path)) from exc
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size,
           _settings_key(cfg), _layout_key(cfg, layout), bool(verify))

    with _cache_lock:
        cached = _cache.get(key)
    if cached is not None:
        return copy.deepcopy(cached)

    text = path.read_text(encoding="utf-8", errors="replace")
    estimate = estimate_text(text, cfg=cfg, layout=layout, verify=verify)
    with _cache_lock:
        if len(_cache) >= _CACHE_LIMIT:
            for old_key in list(_cache)[: _CACHE_LIMIT // 4]:
                _cache.pop(old_key, None)
        _cache[key] = copy.deepcopy(estimate)
    return estimate


def _mid_ms(low, high) -> float:
    low = max(0, int(low or 0))
    high = max(0, int(high or 0))
    if high < low:
        low, high = high, low
    return (low + high) / 2000.0


def _resolve(root: Path, relative: str):
    relative = str(relative or "").replace("\\", "/").strip("/")
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _completed_lines(estimate, entry) -> int:
    """Lines already typed according to the saved block progress."""
    if estimate is None:
        return 0
    if entry.get("status") == "done":
        return estimate.lines
    progress = entry.get("progress")
    if not isinstance(progress, dict):
        return 0
    saved_hash = str(progress.get("hash") or "")
    if saved_hash and estimate.digest and saved_hash != estimate.digest:
        # The file changed since the saved progress; it starts from the top.
        return 0
    try:
        saved_units = int(progress.get("units") or 0)
        saved_index = int(progress.get("index") or 0)
    except (TypeError, ValueError):
        return 0
    if saved_units != estimate.units:
        return 0
    index = max(0, min(estimate.units, saved_index))
    return sum(estimate.unit_lines[:index])


def segment_ends(weights, segment_count) -> list:
    """Return exclusive end indexes for equal-typing-time file segments.

    ``weights`` is one duration per parser unit. When the weights are all zero
    (or missing), units are split evenly by count instead.
    """
    weights = [max(0.0, float(weight or 0)) for weight in (weights or [])]
    total_units = len(weights)
    if total_units <= 0:
        return []
    try:
        count = max(1, min(int(segment_count or 1), total_units))
    except (TypeError, ValueError):
        count = 1
    if count == 1:
        return [total_units]

    total = sum(weights)
    if total <= 0:
        weights = [1.0] * total_units
        total = float(total_units)

    cumulative = []
    running = 0.0
    for weight in weights:
        running += weight
        cumulative.append(running)

    ends = []
    previous = 0
    for part in range(1, count):
        target = total * part / count
        index = bisect_left(cumulative, target) + 1
        # Leave at least one unit for each remaining segment.
        index = max(previous + 1, min(total_units - (count - part), index))
        ends.append(index)
        previous = index
    ends.append(total_units)
    return ends


def _effective_segment_count(entry, estimate) -> int:
    try:
        count = max(1, int(entry.get("segment_count") or 1))
    except (TypeError, ValueError):
        count = 1
    if estimate is not None and estimate.units:
        count = min(count, estimate.units)
    return count


def _segment_break_seconds(entry, segment_count: int) -> float:
    """Midpoint of every break between the file's actual segments."""
    if segment_count <= 1:
        return 0.0
    raw_breaks = entry.get("segment_breaks")
    breaks = raw_breaks if isinstance(raw_breaks, list) else []
    total = 0.0
    for index in range(segment_count - 1):
        item = breaks[index] if index < len(breaks) else {}
        item = item if isinstance(item, dict) else {}
        low = item.get("break_min_ms", item.get("min_ms"))
        high = item.get("break_max_ms", item.get("max_ms"))
        total += _mid_ms(
            low if low is not None else queue_module.DEFAULT_SEGMENT_BREAK_MIN_MS,
            high if high is not None else queue_module.DEFAULT_SEGMENT_BREAK_MAX_MS)
    return total


def estimate_queue(queue_data: dict, workspace_root, cfg=None, verify: bool = False) -> dict:
    """Return a copy of ``queue_data`` enriched with per-file estimates."""
    cfg = cfg or config.cfg
    root = Path(workspace_root).resolve() if workspace_root else None
    layout = ergonomics.effective_layout(cfg)
    data = copy.deepcopy(queue_data or {})
    sessions = [session for session in data.get("sessions", []) if session.get("files")]

    queue_totals = {"typing_seconds": 0.0, "pause_seconds": 0.0,
                    "break_seconds": 0.0, "segment_seconds": 0.0,
                    "total_seconds": 0.0, "skipped": 0, "normalized": 0,
                    "lines": 0, "lines_done": 0, "lines_remaining": 0}

    for session_index, session in enumerate(sessions):
        last_session = session_index == len(sessions) - 1
        files = session.get("files", [])
        session_totals = {"typing_seconds": 0.0, "pause_seconds": 0.0,
                          "break_seconds": 0.0, "segment_seconds": 0.0,
                          "total_seconds": 0.0, "skipped": 0, "normalized": 0,
                          "lines": 0, "lines_done": 0, "lines_remaining": 0}
        break_seconds = _mid_ms(session.get("break_min_ms", 0),
                                session.get("break_max_ms", 0))

        file_data = []
        for entry in files:
            estimate = None
            error = ""
            missing = False
            empty = False
            size = 0
            source = _resolve(root, entry.get("path", "")) if root else None
            if source is None or not source.is_file():
                missing = True
                error = "File not found in this workspace."
            else:
                try:
                    size = source.stat().st_size
                    empty = size == 0
                    if empty:
                        error = "File is empty."
                    elif size > 20 * 1024 * 1024:
                        error = "File is too large to estimate."
                    else:
                        estimate = estimate_file(source, cfg=cfg, layout=layout, verify=verify)
                        if estimate.characters == 0 and estimate.skipped:
                            error = "Only unsupported characters."
                except (OSError, ValueError) as exc:
                    error = str(exc)

            file_data.append({
                "entry": entry,
                "estimate": estimate,
                "error": error,
                "missing": missing,
                "empty": empty,
                "size": size,
                "usable": (not missing and not empty and estimate is not None
                           and (estimate.characters > 0 or estimate.seconds > 0)),
                "pause_mid": _mid_ms(entry.get("pause_min_ms", 0),
                                     entry.get("pause_max_ms", 0)),
            })

        usable_rank = {}
        rank = 0
        for index, item in enumerate(file_data):
            if item["usable"]:
                usable_rank[index] = rank
                rank += 1
        for file_index, item in enumerate(file_data):
            entry = item["entry"]
            usable = item["usable"]
            file_pause = 0.0
            file_break = 0.0
            if usable:
                rank = usable_rank[file_index]
                if rank < len(usable_rank) - 1:
                    file_pause = item["pause_mid"]
                elif not last_session:
                    file_break = break_seconds

            estimate = item["estimate"]
            typing_seconds = estimate.seconds if estimate else 0.0
            weights = []
            if estimate:
                weights = estimate.unit_typing_seconds or [1.0] * estimate.units
            ends = segment_ends(
                weights, _effective_segment_count(entry, estimate)) if estimate else []
            segment_total = len(ends)
            segment_seconds = _segment_break_seconds(entry, segment_total) if estimate else 0.0
            total_seconds = typing_seconds + file_pause + file_break + segment_seconds
            lines = estimate.lines if estimate else 0
            lines_done = _completed_lines(estimate, entry)
            if entry.get("status") == "done":
                lines_done = lines
            lines_done = max(0, min(lines, lines_done))
            entry["estimate"] = {
                "typing_seconds": round(typing_seconds, 3),
                "pause_seconds": round(file_pause, 3),
                "break_seconds": round(file_break, 3),
                "segment_seconds": round(segment_seconds, 3),
                "total_seconds": round(total_seconds, 3),
                "size": item["size"],
                "missing": item["missing"],
                "empty": item["empty"],
                "error": item["error"],
                "usable": usable,
                "segments": segment_total,
                "segment_ends": ends,
                "skipped": estimate.skipped if estimate else 0,
                "normalized": estimate.normalized if estimate else 0,
                "characters": estimate.characters if estimate else 0,
                "words": estimate.words if estimate else 0,
                "lines": lines,
                "lines_done": lines_done,
                "lines_remaining": max(0, lines - lines_done),
                "units": estimate.units if estimate else 0,
                "breakdown": estimate.as_dict() if estimate else None,
            }
            for key in ("typing_seconds", "pause_seconds", "break_seconds",
                        "segment_seconds", "total_seconds", "skipped", "normalized",
                        "lines", "lines_done", "lines_remaining"):
                session_totals[key] += entry["estimate"][key]

        session["estimate"] = {key: round(value, 3) for key, value in session_totals.items()}
        session["pending_count"] = sum(
            1 for entry in files if entry.get("status") != "done")
        session["done_count"] = sum(
            1 for entry in files if entry.get("status") == "done")
        for key in queue_totals:
            queue_totals[key] += session_totals[key]

    data["estimate"] = {key: round(value, 3) for key, value in queue_totals.items()}
    data["file_count"] = sum(len(session.get("files", [])) for session in sessions)
    data["pending_count"] = sum(
        1 for session in sessions for entry in session.get("files", [])
        if entry.get("status") != "done")
    return data
