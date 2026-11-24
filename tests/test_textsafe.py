"""Unsupported characters are sanitized instead of crashing the driver."""

from pytyper import textsafe


def test_printable_ascii_and_whitespace_pass_through():
    text = "a b\tc\nd"
    result = textsafe.sanitize(text)
    assert result.text == text
    assert result.skipped_total == 0
    assert result.normalized_total == 0


def test_typographic_characters_are_normalized():
    result = textsafe.sanitize(
        "\u201cquoted\u201d \u2013 dash \u2026 \u00a0space \ufeff")
    assert result.text == '"quoted" - dash ...  space '
    assert result.skipped_total == 0
    assert result.normalized_total == 6


def test_unsupported_characters_are_skipped_and_counted():
    result = textsafe.sanitize("caf\u00e9 \U0001F600")
    assert result.text == "caf "
    assert result.skipped_total == 2
    report = result.report()
    assert report["skipped"] == 2
    assert {item["char"] for item in report["skipped_chars"]} == {"\u00e9", "\U0001F600"}


def test_normalize_can_be_disabled():
    result = textsafe.sanitize("\u201cok\u201d", normalize=False)
    assert result.text == "ok"
    assert result.skipped_total == 2
    assert result.normalized_total == 0


def test_crlf_and_cr_are_converted_to_lf():
    assert textsafe.sanitize("a\r\nb\rc").text == "a\nb\nc"


def test_typed_text_expands_tabs():
    assert textsafe.typed_text("a\tb", tab_spaces=2) == "a  b"


def test_is_supported_matches_driver_limits():
    assert textsafe.is_supported("a")
    assert textsafe.is_supported("\n")
    assert not textsafe.is_supported("\u00e9")
    assert not textsafe.is_supported("backspace")
