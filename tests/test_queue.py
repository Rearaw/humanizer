"""Queue model, persistence and session boundaries."""

import json
from pathlib import Path

from pytyper import queue


def test_normalize_defaults_and_range_swapping():
    data = queue.normalize({
        "sessions": [{
            "name": "One",
            "break_min_ms": 9000,
            "break_max_ms": 1000,
            "files": [
                {"path": "src/a.py", "pause_min_ms": 5000, "pause_max_ms": 1000},
                {"path": "src\\b.py"},
            ],
        }],
        "unknown_key": "ignored",
    })
    session = data["sessions"][0]
    assert session["break_min_ms"] == 1000
    assert session["break_max_ms"] == 9000
    assert [entry["path"] for entry in session["files"]] == ["src/a.py", "src/b.py"]
    assert session["files"][0]["pause_min_ms"] == 1000
    assert session["files"][0]["pause_max_ms"] == 5000
    assert session["files"][1]["pause_min_ms"] == queue.DEFAULT_FILE_PAUSE_MIN_MS
    assert "unknown_key" not in data


def test_normalize_file_segments_and_per_segment_breaks():
    data = queue.normalize({
        "sessions": [{
            "files": [{
                "path": "long.py",
                "segment_count": 3,
                "segment_breaks": [
                    {"break_min_ms": 90000, "break_max_ms": 60000},
                    {"min_ms": 120000, "max_ms": 180000},
                ],
            }, {
                "path": "one.py",
                "segment_count": 99,
            }],
        }],
    })
    segmented, plain = data["sessions"][0]["files"]
    assert segmented["segment_count"] == 3
    assert segmented["segment_breaks"] == [
        {"break_min_ms": 60000, "break_max_ms": 90000},
        {"break_min_ms": 120000, "break_max_ms": 180000},
    ]
    assert plain["segment_count"] == queue.MAX_SEGMENTS
    assert len(plain["segment_breaks"]) == queue.MAX_SEGMENTS - 1
    assert plain["segment_breaks"][0] == {
        "break_min_ms": queue.DEFAULT_SEGMENT_BREAK_MIN_MS,
        "break_max_ms": queue.DEFAULT_SEGMENT_BREAK_MAX_MS,
    }


def test_normalize_skips_entries_without_a_path_and_clamps_status():
    data = queue.normalize({
        "sessions": [{"files": [
            {"path": ""},
            {"path": "a.py", "status": "weird", "actual_ms": -5, "skipped": -2},
        ]}],
    })
    files = data["sessions"][0]["files"]
    assert len(files) == 1
    assert files[0]["status"] == "pending"
    assert files[0]["actual_ms"] == 0
    assert files[0]["skipped"] == 0


def test_store_round_trip_and_runtime_merge(tmp_path):
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.load()
    saved = store.save({
        "sessions": [{
            "id": "s1",
            "name": "Session 1",
            "files": [{"id": "f1", "path": "a.py"}],
        }],
    })
    assert saved["sessions"][0]["files"][0]["id"] == "f1"

    store.set_progress("f1", "abc", 3, 10)
    store.set_status("f1", "typing")
    store.set_actual("f1", 1234)

    # The web UI saves a queue payload without runtime fields; those must stay.
    data = store.save({
        "sessions": [{
            "id": "s1",
            "name": "Renamed",
            "files": [{"id": "f1", "path": "a.py"}],
        }],
    })
    entry = data["sessions"][0]["files"][0]
    assert data["sessions"][0]["name"] == "Renamed"
    assert entry["status"] == "typing"
    assert entry["progress"] == {"hash": "abc", "index": 3, "units": 10}
    assert entry["actual_ms"] == 1234


def test_reset_and_clear(tmp_path):
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.save({"sessions": [{"files": [{"id": "f1", "path": "a.py"}]}]})
    store.set_status("f1", "done")
    store.set_progress("f1", "h", 5, 5)
    store.reset_runtime()
    entry = store.snapshot()["sessions"][0]["files"][0]
    assert entry["status"] == "pending"
    assert entry["progress"]["index"] == 0
    store.clear()
    assert store.snapshot()["sessions"] == []


def test_pending_entries_filters_done_and_moves_session_break():
    data = queue.normalize({"sessions": [
        {"id": "s1", "name": "One", "files": [
            {"id": "a", "path": "a.py"},
            {"id": "b", "path": "b.py", "status": "done"},
        ]},
        {"id": "s2", "name": "Two", "files": [
            {"id": "c", "path": "c.py"},
            {"id": "d", "path": "d.py"},
        ]},
    ]})
    entries = queue.pending_entries(data)
    assert [entry["file"]["id"] for entry in entries] == ["a", "c", "d"]
    first, second, third = entries
    assert first["last_in_session"] is True
    assert first["last_session"] is False
    assert first["file_index"] == 1
    assert first["file_total"] == 2
    assert second["session_index"] == 2
    assert second["session_total"] == 2
    assert second["last_in_session"] is False
    assert third["last_in_session"] is True
    assert third["last_session"] is True


def test_queue_file_is_valid_json_after_save(tmp_path):
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.save({"sessions": [{"files": [{"path": "a.py"}]}]})
    loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    assert loaded["version"] == queue.VERSION
