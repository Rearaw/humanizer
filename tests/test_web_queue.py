"""Queue HTTP endpoints (no typing thread is started)."""

import pytest

from pytyper import queue as queue_module
from pytyper import web, workspace


@pytest.fixture
def client(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("b = 2\n", encoding="utf-8")
    ws = workspace.Workspace(tmp_path, "test")
    monkeypatch.setattr(web, "_workspace", lambda: ws)
    web.app.config.update(TESTING=True)
    return web.app.test_client(), tmp_path


def sample_queue():
    return {"sessions": [{
        "id": "s1",
        "name": "Session 1",
        "break_min_ms": 60000,
        "break_max_ms": 120000,
        "files": [
            {"id": "f1", "path": "a.py", "pause_min_ms": 1000, "pause_max_ms": 3000},
            {"id": "f2", "path": "b.py"},
        ],
    }]}


def test_queue_save_get_and_estimates(client):
    http, root = client
    response = http.post("/api/queue", json=sample_queue())
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    saved = data["queue"]
    assert saved["pending_count"] == 2
    assert saved["estimate"]["total_seconds"] > 0
    assert saved["estimate"]["lines"] == 2
    assert saved["estimate"]["lines_remaining"] == 2
    assert saved["sessions"][0]["files"][0]["estimate"]["pause_seconds"] == 2.0
    assert saved["sessions"][0]["files"][0]["estimate"]["lines"] == 1
    assert saved["sessions"][0]["files"][0]["estimate"]["lines_remaining"] == 1

    response = http.get("/api/queue")
    assert response.status_code == 200
    assert response.get_json()["queue"]["file_count"] == 2

    response = http.post("/api/queue/estimate", json=sample_queue())
    assert response.status_code == 200
    assert response.get_json()["queue"]["pending_count"] == 2


def test_queue_segment_settings_round_trip(client):
    http, root = client
    (root / "long.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    payload = {"sessions": [{
        "id": "s1",
        "files": [{
            "id": "long",
            "path": "long.py",
            "segment_count": 3,
            "segment_breaks": [
                {"break_min_ms": 10000, "break_max_ms": 10000},
                {"break_min_ms": 20000, "break_max_ms": 20000},
            ],
        }],
    }]}

    response = http.post("/api/queue", json=payload)
    assert response.status_code == 200
    entry = response.get_json()["queue"]["sessions"][0]["files"][0]
    assert entry["segment_count"] == 3
    assert entry["segment_breaks"] == [
        {"break_min_ms": 10000, "break_max_ms": 10000},
        {"break_min_ms": 20000, "break_max_ms": 20000},
    ]
    assert entry["estimate"]["segments"] == 3
    assert entry["estimate"]["segment_seconds"] == 30.0


def test_queue_rejects_paths_outside_the_workspace(client):
    http, _root = client
    payload = sample_queue()
    payload["sessions"][0]["files"][0]["path"] = "../escape.py"
    response = http.post("/api/queue", json=payload)
    assert response.status_code == 400
    assert "outside" in response.get_json()["error"].lower()


def test_queue_reset_and_clear(client):
    http, root = client
    http.post("/api/queue", json=sample_queue())
    store = queue_module.QueueStore(root / queue_module.QUEUE_FILENAME)
    store.load()
    store.set_status("f1", "done")
    store.set_progress("f1", "h", 2, 2)

    response = http.post("/api/queue/reset", json={})
    assert response.status_code == 200
    entry = response.get_json()["queue"]["sessions"][0]["files"][0]
    assert entry["status"] == "pending"
    assert entry["progress"]["index"] == 0

    response = http.post("/api/queue/clear", json={})
    assert response.status_code == 200
    assert response.get_json()["queue"]["sessions"] == []


def test_queue_start_calls_controller(client, monkeypatch):
    http, root = client
    http.post("/api/queue", json=sample_queue())
    calls = {}

    def fake_start(workspace_root, queue_path, **kwargs):
        calls["workspace_root"] = workspace_root
        calls["queue_path"] = queue_path
        calls["kwargs"] = kwargs
        return True, ""

    monkeypatch.setattr(web.controller, "start_queue", fake_start)
    response = http.post("/api/queue/start", json={"focus_vscode": True})
    assert response.status_code == 200
    assert calls["workspace_root"] == str(root)
    assert calls["queue_path"].endswith(queue_module.QUEUE_FILENAME)
    assert calls["kwargs"]["focus_vscode"] is True


def test_state_includes_queue(client):
    http, _root = client
    http.post("/api/queue", json=sample_queue())
    response = http.get("/api/state")
    assert response.status_code == 200
    assert response.get_json()["queue"]["file_count"] == 2


def test_file_endpoint_reports_unsupported_characters(client):
    http, root = client
    (root / "unicode.py").write_text("caf\u00e9 \u201cok\u201d\n", encoding="utf-8")
    response = http.get("/api/file?path=unicode.py")
    assert response.status_code == 200
    report = response.get_json()["file"]["sanitize"]
    assert report["skipped"] == 1
    assert report["normalized"] == 2
