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
    monkeypatch.setattr(config.cfg, "BASE_CHAR_DELAY_MS", 50)
    monkeypatch.setattr(config.cfg, "MIN_CHAR_DELAY_MS", 10)
    monkeypatch.setattr(config.cfg, "MAX_CHAR_DELAY_MS", 200)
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
