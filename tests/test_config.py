"""Config loading and the legacy millisecond-to-WPM migration."""

import json

import pytest

from pytyper import config, settings


@pytest.fixture(autouse=True)
def restore_config():
    original = config.cfg
    loaded = config.loaded_path
    yield
    config.cfg = original
    config.loaded_path = loaded


def test_legacy_base_delay_is_migrated_to_wpm(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"BASE_CHAR_DELAY_MS": 250}), encoding="utf-8")

    cfg = config.load_config(str(path))

    assert cfg.TYPING_WPM == 48
    assert not hasattr(cfg, "BASE_CHAR_DELAY_MS")


def test_explicit_wpm_wins_over_legacy_delay(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "BASE_CHAR_DELAY_MS": 250,
        "TYPING_WPM": 75,
    }), encoding="utf-8")

    cfg = config.load_config(str(path))

    assert cfg.TYPING_WPM == 75


def test_schema_replaces_the_old_delay_bounds_with_wpm():
    keys = {entry["key"] for entry in settings.schema()}
    assert "TYPING_WPM" in keys
    assert not keys & {
        "BASE_CHAR_DELAY_MS", "MIN_CHAR_DELAY_MS", "MAX_CHAR_DELAY_MS",
    }
