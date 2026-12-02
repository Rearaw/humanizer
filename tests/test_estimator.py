"""Deterministic estimates for files, pauses, sessions and whole queues."""

import pytest

from pytyper import config, estimator, queue


@pytest.fixture(autouse=True)
def stable_config(monkeypatch):
    monkeypatch.setattr(config.cfg, "DRUNKEN_ENABLED", False)
    monkeypatch.setattr(config.cfg, "VERIFY_TYPED_LINES", False)
    monkeypatch.setattr(config.cfg, "ERGONOMICS_ENABLED", True)
    monkeypatch.setattr(config.cfg, "ERGONOMICS_AUTO_DETECT_LAYOUT", False)
    monkeypatch.setattr(config.cfg, "KEYBOARD_LAYOUT", "qwerty")
    monkeypatch.setattr(config.cfg, "PAUSE_MIN_MS", 100)
    monkeypatch.setattr(config.cfg, "PAUSE_MAX_MS", 200)
    monkeypatch.setattr(config.cfg, "THINK_PAUSE_MIN_MS", 0)
    monkeypatch.setattr(config.cfg, "THINK_PAUSE_MAX_MS", 0)
    monkeypatch.setattr(config.cfg, "NEWLINE_DELAY_MS", 0)
    monkeypatch.setattr(config.cfg, "TYPING_WPM", 60)
    monkeypatch.setattr(config.cfg, "WORD_SPEED_VARIATION_PERCENT", 0)
    monkeypatch.setattr(config.cfg, "FATIGUE_PERCENT_PER_1000_WORDS", 0)
    monkeypatch.setattr(config.cfg, "NORMALIZE_UNICODE", True)


def test_empty_text_has_no_time():
    result = estimator.estimate_text("")
    assert result.seconds == 0
    assert result.characters == 0


def test_longer_text_takes_longer():
    short = estimator.estimate_text("x = 1\n")
    long = estimator.estimate_text("x = 1\n" * 40)
    assert long.seconds > short.seconds
    assert long.characters > short.characters


def test_estimate_counts_skipped_characters():
    result = estimator.estimate_text("caf\u00e9 \U0001F600")
    assert result.skipped == 2


def test_legacy_timing_is_used_when_ergonomics_is_off(monkeypatch):
    monkeypatch.setattr(config.cfg, "ERGONOMICS_ENABLED", False)
    result = estimator.estimate_text("abc")
    assert result.typing_seconds > 0


def test_verification_adds_overhead():
    plain = estimator.estimate_text("a\nb\n", verify=False)
    verified = estimator.estimate_text("a\nb\n", verify=True)
    assert verified.seconds > plain.seconds


def test_estimate_counts_lines_per_unit():
    result = estimator.estimate_text("a = 1\nb = 2\nc = 3\n")
    assert result.lines == 3
    assert result.units == 3
    assert result.unit_lines == [1, 1, 1]
    assert "unit_lines" not in result.as_dict()


def test_estimate_does_not_retype_word_prefixes():
    text = "one two three\n"
    result = estimator.estimate_text(text)
    assert result.characters == len(text)
    assert result.words == 3


def test_wpm_target_is_the_average_clean_speed():
    text = ("def add(a, b):\n    return a + b\n\n" * 40)
    result = estimator.estimate_text(text)
    assert result.typing_wpm == pytest.approx(60.0, rel=0.02)
    assert result.effective_wpm > 0


def test_drunken_typos_lower_the_effective_wpm(monkeypatch):
    monkeypatch.setattr(config.cfg, "DRUNKEN_ENABLED", True)
    monkeypatch.setattr(config.cfg, "DRUNKEN_LEVEL", "high")
    text = ("def add(a, b):\n    return a + b\n\n" * 40)
    result = estimator.estimate_text(text)
    assert result.drunken_seconds > 0
    assert result.typing_wpm < result.target_wpm


def test_queue_totals_and_pause_placement(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("b = 2\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "name": "One",
        "break_min_ms": 60000,
        "break_max_ms": 60000,
        "files": [
            {"id": "a", "path": "a.py", "pause_min_ms": 10000, "pause_max_ms": 10000},
            {"id": "b", "path": "b.py"},
        ],
    }]})
    enriched = estimator.estimate_queue(data, tmp_path)
    session = enriched["sessions"][0]
    first, second = session["files"]

    assert first["estimate"]["pause_seconds"] == 10.0
    assert first["estimate"]["break_seconds"] == 0
    assert second["estimate"]["pause_seconds"] == 0
    # Last session: no break after the final file.
    assert second["estimate"]["break_seconds"] == 0
    assert session["estimate"]["total_seconds"] == pytest.approx(
        first["estimate"]["typing_seconds"] + 10.0 + second["estimate"]["typing_seconds"])
    assert enriched["estimate"]["total_seconds"] == pytest.approx(
        session["estimate"]["total_seconds"])


def test_queue_file_segments_split_typing_and_add_breaks(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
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

    enriched = estimator.estimate_queue(data, tmp_path)
    entry = enriched["sessions"][0]["files"][0]
    estimate = entry["estimate"]

    assert estimate["segments"] == 3
    assert estimate["segment_ends"] == [1, 2, 3]
    assert estimate["segment_seconds"] == 30.0
    assert estimate["total_seconds"] == pytest.approx(
        estimate["typing_seconds"] + estimate["segment_seconds"])
    assert enriched["sessions"][0]["estimate"]["segment_seconds"] == 30.0
    assert enriched["estimate"]["segment_seconds"] == 30.0


def test_segment_split_uses_typing_time_not_line_count():
    ends = estimator.segment_ends([1.0, 1.0, 8.0], 2)
    assert ends == [2, 3]
    assert estimator.segment_ends([], 3) == []
    assert estimator.segment_ends([0.0, 0.0, 0.0], 2) == [2, 3]


def test_queue_totals_include_total_and_remaining_lines(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    a_estimate = estimator.estimate_file(tmp_path / "a.py")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "files": [
            {
                "id": "a",
                "path": "a.py",
                "status": "typing",
                "progress": {"hash": a_estimate.digest, "index": 1, "units": 3},
            },
            {"id": "b", "path": "b.py", "status": "done"},
        ],
    }]})

    enriched = estimator.estimate_queue(data, tmp_path)
    first, second = enriched["sessions"][0]["files"]

    assert first["estimate"]["lines"] == 3
    assert first["estimate"]["lines_done"] == 1
    assert first["estimate"]["lines_remaining"] == 2
    assert second["estimate"]["lines"] == 2
    assert second["estimate"]["lines_remaining"] == 0

    session = enriched["sessions"][0]["estimate"]
    assert session["lines"] == 5
    assert session["lines_done"] == 3
    assert session["lines_remaining"] == 2
    assert enriched["estimate"]["lines"] == 5
    assert enriched["estimate"]["lines_remaining"] == 2


def test_stale_progress_does_not_consume_lines(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    data = queue.normalize({"sessions": [{
        "id": "s1",
        "files": [{
            "id": "a",
            "path": "a.py",
            "status": "typing",
            "progress": {"hash": "old-hash", "index": 1, "units": 3},
        }],
    }]})

    enriched = estimator.estimate_queue(data, tmp_path)
    entry = enriched["sessions"][0]["files"][0]["estimate"]

    assert entry["lines"] == 3
    assert entry["lines_done"] == 0
    assert entry["lines_remaining"] == 3


def test_session_break_goes_to_the_last_usable_file(tmp_path):
    (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
    data = queue.normalize({"sessions": [
        {"id": "s1", "break_min_ms": 30000, "break_max_ms": 30000, "files": [
            {"id": "a", "path": "a.py"},
            {"id": "missing", "path": "missing.py"},
        ]},
        {"id": "s2", "files": [{"id": "b", "path": "a.py"}]},
    ]})
    enriched = estimator.estimate_queue(data, tmp_path)
    first_session = enriched["sessions"][0]
    assert first_session["files"][0]["estimate"]["break_seconds"] == 30.0
    assert first_session["files"][1]["estimate"]["usable"] is False
    assert first_session["files"][1]["estimate"]["pause_seconds"] == 0
