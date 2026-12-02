"""Queue preparation helpers and a full scheduler run with fake typing."""

import time

from pytyper import config, controller, devices, queue
from pytyper import mouse as mouse_module
from pytyper import typer as typer_module
from pytyper import vscode


def test_prepare_entries_skips_missing_and_moves_the_break(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    data = queue.normalize({"sessions": [
        {"id": "s1", "name": "One", "files": [
            {"id": "a", "path": "a.py"},
            {"id": "m", "path": "missing.py"},
        ]},
        {"id": "s2", "name": "Two", "files": [
            {"id": "b", "path": "a.py"},
        ]},
    ]})
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.load()
    store.save(data)
    entries = queue.pending_entries(store.snapshot())
    estimates = {
        file_id: {"typing_seconds": 5.0, "pause_seconds": 1.0,
                  "break_seconds": 0.0, "total_seconds": 6.0}
        for file_id in ("a", "m", "b")
    }

    usable = controller._prepare_queue_entries(entries, estimates, tmp_path, store)

    assert [info["file"]["id"] for info in usable] == ["a", "b"]
    assert store.snapshot()["sessions"][0]["files"][1]["status"] == "skipped"

    first, second = usable
    assert first["last_in_session"] is True
    assert first["last_session"] is False
    assert first["file_index"] == 1
    assert first["file_total"] == 1
    assert first["lines"] == 1
    assert first["unit_lines"] == [1]
    assert estimates["a"]["pause_seconds"] == 0
    # Default session break: midpoint of 4-7 minutes.
    assert estimates["a"]["break_seconds"] == 330.0
    assert estimates["a"]["total_seconds"] == 335.0
    assert second["last_session"] is True
    assert estimates["b"]["break_seconds"] == 0


def test_prepare_entries_assigns_file_pauses_between_files(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("b = 2\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "files": [
            {"id": "a", "path": "a.py", "pause_min_ms": 10000, "pause_max_ms": 20000},
            {"id": "b", "path": "b.py"},
        ],
    }]})
    store = queue.QueueStore(tmp_path / queue.QUEUE_FILENAME)
    store.load()
    store.save(data)
    entries = queue.pending_entries(store.snapshot())
    estimates = {
        file_id: {"typing_seconds": 5.0, "pause_seconds": 0.0,
                  "break_seconds": 0.0, "total_seconds": 5.0}
        for file_id in ("a", "b")
    }

    usable = controller._prepare_queue_entries(entries, estimates, tmp_path, store)

    assert estimates["a"]["pause_seconds"] == 15.0
    assert estimates["b"]["pause_seconds"] == 0
    assert estimates["b"]["break_seconds"] == 0
    assert usable[0]["last_in_session"] is False
    assert usable[1]["last_in_session"] is True


def test_mirror_matches_expands_tabs(tmp_path, monkeypatch):
    monkeypatch.setattr(config.cfg, "TAB_SPACES", 4)
    target = tmp_path / "copy.py"
    target.write_text("def x():\n    return 1\n", encoding="utf-8")
    units = ["def x():\n", "\treturn 1\n"]
    assert controller._mirror_matches(target, units, 2) is True
    target.write_text("something else\n", encoding="utf-8")
    assert controller._mirror_matches(target, units, 2) is False


def test_start_queue_rejects_an_empty_queue(tmp_path):
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.save(queue.empty_queue())
    ok, error = controller.start_queue(str(tmp_path), str(path))
    assert ok is False
    assert "unfinished" in error


def test_start_queue_rejects_a_missing_workspace(tmp_path):
    ok, error = controller.start_queue(str(tmp_path / "nope"), str(tmp_path / "q.json"))
    assert ok is False
    assert "workspace" in error.lower()


def test_full_queue_run_uses_pauses_and_breaks(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("b = 2\n", encoding="utf-8")
    data = queue.normalize({"sessions": [
        {"id": "s1", "name": "One", "break_min_ms": 10000, "break_max_ms": 10000,
         "files": [
             {"id": "a", "path": "a.py", "pause_min_ms": 5000, "pause_max_ms": 5000},
             {"id": "b", "path": "b.py"},
         ]},
        {"id": "s2", "name": "Two", "break_min_ms": 10000, "break_max_ms": 10000,
         "files": [{"id": "c", "path": "a.py"}]},
    ]})
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.load()
    store.save(data)

    typed = []
    waits = []

    class FakeTyper:
        def __init__(self, mouse=None, **kwargs):
            self.mouse = mouse
            self.corrections = 0
            self.mistakes = 0
            self.words = 0
            self.skips = 0
            self.last_skip = ""

        def type_unit(self, unit):
            typed.append(unit)

        def flush(self):
            pass

        def goto_home(self):
            pass

        def goto_end(self):
            pass

    class FakeMouse:
        def begin(self):
            pass

        def maybe_action(self):
            pass

    monkeypatch.setattr(devices, "configure", lambda **kwargs: {
        "keyboard": 1, "mouse": 11, "warnings": [],
    })
    monkeypatch.setattr(mouse_module, "MouseController", FakeMouse)
    monkeypatch.setattr(typer_module, "Typer", FakeTyper)
    monkeypatch.setattr(vscode, "status", lambda: {"installed": False, "cli": None})
    monkeypatch.setattr(controller, "_countdown", lambda seconds: waits.append(("countdown", seconds)))
    monkeypatch.setattr(controller, "_sleep", lambda seconds: None)
    monkeypatch.setattr(controller, "_unit_pause_ms", lambda size: 0)
    monkeypatch.setattr(controller, "_wait_interval",
                        lambda seconds, kind, message_fn, on_tick=None: waits.append((kind, seconds)))

    ok, error = controller.start_queue(str(tmp_path), str(path),
                                       start_delay_ms=0, focus_vscode=False)
    assert ok is True, error
    controller._thread.join(timeout=5)
    assert not controller._thread.is_alive()

    status = controller.snapshot()
    assert status["phase"] == "done", status
    assert typed == ["a = 1\n", "b = 2\n", "a = 1\n"]
    assert [kind for kind, _ in waits] == ["countdown", "file-pause", "session-break"]
    assert status["queue_lines_total"] == 3
    assert status["queue_lines_remaining"] == 0

    final = store.load()
    files = [entry for session in final["sessions"] for entry in session["files"]]
    assert [entry["status"] for entry in files] == ["done", "done", "done"]
    assert all(entry["progress"]["index"] == 1 for entry in files)
    assert all(entry["progress"]["hash"] for entry in files)


def test_full_queue_run_uses_segment_breaks(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "name": "One",
        "files": [{
            "id": "a",
            "path": "a.py",
            "segment_count": 3,
            "segment_breaks": [
                {"break_min_ms": 10000, "break_max_ms": 10000},
                {"break_min_ms": 20000, "break_max_ms": 20000},
            ],
        }],
    }]})
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.load()
    store.save(data)

    typed = []
    waits = []

    class FakeTyper:
        def __init__(self, mouse=None, **kwargs):
            self.mouse = mouse
            self.corrections = 0
            self.mistakes = 0
            self.words = 0
            self.skips = 0
            self.last_skip = ""

        def type_unit(self, unit):
            typed.append(unit)

        def flush(self):
            pass

        def goto_home(self):
            pass

        def goto_end(self):
            pass

    class FakeMouse:
        def begin(self):
            pass

        def maybe_action(self):
            pass

    monkeypatch.setattr(devices, "configure", lambda **kwargs: {
        "keyboard": 1, "mouse": 11, "warnings": [],
    })
    monkeypatch.setattr(mouse_module, "MouseController", FakeMouse)
    monkeypatch.setattr(typer_module, "Typer", FakeTyper)
    monkeypatch.setattr(vscode, "status", lambda: {"installed": False, "cli": None})
    monkeypatch.setattr(controller, "_countdown", lambda seconds: waits.append(("countdown", seconds)))
    monkeypatch.setattr(controller, "_sleep", lambda seconds: None)
    monkeypatch.setattr(controller, "_unit_pause_ms", lambda size: 0)
    monkeypatch.setattr(controller, "_wait_interval",
                        lambda seconds, kind, message_fn, on_tick=None: waits.append((kind, seconds)))

    ok, error = controller.start_queue(str(tmp_path), str(path),
                                       start_delay_ms=0, focus_vscode=False)
    assert ok is True, error
    controller._thread.join(timeout=5)
    assert not controller._thread.is_alive()

    status = controller.snapshot()
    assert status["phase"] == "done", status
    assert typed == ["a = 1\n", "b = 2\n", "c = 3\n"]
    assert [kind for kind, _ in waits] == ["countdown", "segment-break", "segment-break"]
    assert [seconds for kind, seconds in waits if kind == "segment-break"] == [10.0, 20.0]
    assert status["queue_segment_total"] == 3
    assert status["queue_segment_index"] == 3

    final = store.load()
    entry = final["sessions"][0]["files"][0]
    assert entry["status"] == "done"
    assert entry["progress"]["index"] == 3


def test_queue_retries_a_missing_vscode_window(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "name": "One",
        "files": [{"id": "a", "path": "a.py"}],
    }]})
    path = tmp_path / queue.QUEUE_FILENAME
    store = queue.QueueStore(path)
    store.load()
    store.save(data)

    typed = []
    waits = []
    focus_calls = []

    class FakeTyper:
        def __init__(self, mouse=None, **kwargs):
            self.mouse = mouse
            self.corrections = 0
            self.mistakes = 0
            self.words = 0
            self.skips = 0
            self.last_skip = ""

        def type_unit(self, unit):
            typed.append(unit)

        def flush(self):
            pass

        def goto_home(self):
            pass

        def goto_end(self):
            pass

    class FakeMouse:
        def begin(self):
            pass

        def maybe_action(self):
            pass

    def fake_focus(target=None, timeout=4.0):
        focus_calls.append((target, timeout))
        return 0 if len(focus_calls) == 1 else 4242

    monkeypatch.setattr(devices, "configure", lambda **kwargs: {
        "keyboard": 1, "mouse": 11, "warnings": [],
    })
    monkeypatch.setattr(mouse_module, "MouseController", FakeMouse)
    monkeypatch.setattr(typer_module, "Typer", FakeTyper)
    monkeypatch.setattr(vscode, "status", lambda: {"installed": True, "cli": "code"})
    monkeypatch.setattr(vscode, "focus", fake_focus)
    monkeypatch.setattr(vscode, "open_path", lambda *args, **kwargs: {})
    monkeypatch.setattr(vscode, "apply_window_mode", lambda *args, **kwargs: True)
    monkeypatch.setattr(vscode, "is_foreground", lambda hwnd: True)
    monkeypatch.setattr(config.cfg, "VSCODE_RETRY_ATTEMPTS", 2)
    monkeypatch.setattr(config.cfg, "VSCODE_RETRY_DELAY_MS", 180000)
    monkeypatch.setattr(controller, "_countdown", lambda seconds: waits.append(("countdown", seconds)))
    monkeypatch.setattr(controller, "_sleep", lambda seconds: None)
    monkeypatch.setattr(controller, "_unit_pause_ms", lambda size: 0)
    monkeypatch.setattr(controller, "_wait_interval",
                        lambda seconds, kind, message_fn, on_tick=None: waits.append((kind, seconds)))

    ok, error = controller.start_queue(str(tmp_path), str(path),
                                       start_delay_ms=0, focus_vscode=True)
    assert ok is True, error
    controller._thread.join(timeout=5)
    assert not controller._thread.is_alive()

    status = controller.snapshot()
    assert status["phase"] == "done", status
    assert typed == ["a = 1\n"]
    assert len(focus_calls) == 2
    assert [kind for kind, _ in waits] == ["countdown", "window-retry"]
    assert waits[1][1] == 180.0
