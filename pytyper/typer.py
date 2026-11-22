import random
import time

import interception

from . import clipboard, config


class Typer:
    """Types source text through Interception and verifies what landed.

    A `MouseController` may be supplied so thinking pauses can include a small
    wheel scroll, and `verify_lines` checks every finished line against the
    source (defeating auto-complete / auto-bracket interference).
    """

    def __init__(self, mouse=None, verify_lines=None, guard=None, on_correction=None):
        self.word_len = 0
        self.words_since_think = 0
        self.mouse = mouse
        self.guard = guard
        self.on_correction = on_correction
        if verify_lines is None:
            verify_lines = bool(getattr(config.cfg, "VERIFY_TYPED_LINES", True))
        self.verify_lines = verify_lines
        self.corrections = 0
        self._line = ""

    def _press(self, key: str, delay_ms: int):
        interception.key_down(key, delay=0)
        interception.key_up(key, delay=0)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)

    def _char_delay(self, word_length: int) -> int:
        cfg = config.cfg
        delay_ms = cfg.BASE_CHAR_DELAY_MS + word_length * 6
        if delay_ms < cfg.MIN_CHAR_DELAY_MS:
            delay_ms = cfg.MIN_CHAR_DELAY_MS
        if delay_ms > cfg.MAX_CHAR_DELAY_MS:
            delay_ms = cfg.MAX_CHAR_DELAY_MS
        delay_ms += random.randint(-15, 15)
        if delay_ms < 10:
            delay_ms = 10
        return delay_ms

    def _think(self):
        cfg = config.cfg
        time.sleep(random.randint(cfg.THINK_PAUSE_MIN_MS, cfg.THINK_PAUSE_MAX_MS) / 1000.0)
        if self.mouse is not None:
            self.mouse.thinking_scroll()

    def _word_finished(self):
        cfg = config.cfg
        self.words_since_think += 1
        if self.words_since_think >= random.randint(cfg.THINK_EVERY_MIN_WORDS,
                                                   cfg.THINK_EVERY_MAX_WORDS):
            self._think()
            self.words_since_think = 0

    def type_unit(self, unit: str):
        from . import controller
        word = ""
        cfg = config.cfg
        for ch in unit:
            if controller.is_stopped():
                return
            controller.wait_while_paused()
            if controller.is_stopped():
                return
            if ch == "\t":
                for _ in range(cfg.TAB_SPACES):
                    self._line += " "
                    self._press(" ", cfg.BASE_CHAR_DELAY_MS)
                continue
            if ch == "\n":
                if word:
                    self._word_finished()
                    word = ""
                self._verify_line()
                self._press("\n", cfg.BASE_CHAR_DELAY_MS + random.randint(0, 40))
                continue
            if ch == " ":
                if word:
                    self._word_finished()
                    word = ""
                self._line += " "
                self._press(" ", cfg.BASE_CHAR_DELAY_MS + random.randint(0, 30))
                continue
            word += ch
            self._line += ch
            self._press(ch, self._char_delay(len(word)))

    def flush(self):
        """Verify the trailing line and clean auto-inserted whitespace."""
        from . import controller
        if controller.is_stopped():
            return
        had_pending = bool(self._line.strip())
        self._verify_line()
        if had_pending or not self.verify_lines or not self._guard_ok():
            return
        # Nothing was typed on the current line, so any whitespace there was
        # auto-inserted by the editor after the last newline. Delete (not
        # Backspace) is safe here because nothing follows the cursor.
        self._press("home", 0)
        self._press("home", 0)
        with interception.hold_key("shift"):
            self._press("end", 0)
        self._press("delete", 0)

    def _guard_ok(self) -> bool:
        if self.guard is None:
            return True
        try:
            return bool(self.guard())
        except Exception:
            return False

    def _copy_line(self):
        # Seed the clipboard with a sentinel so a stale copy from an earlier
        # Ctrl+C is never mistaken for this line, and ignore the empty values
        # the clipboard reports while the copy is still being written.
        sentinel = "\u0000typer-line-check"
        if not clipboard.set_text(sentinel):
            return None
        self._press("home", 0)
        self._press("home", 0)
        with interception.hold_key("shift"):
            self._press("end", 0)
        with interception.hold_key("ctrl"):
            self._press("c", 0)
        for _ in range(14):
            text = clipboard.get_text(timeout=0.25)
            if text and text != sentinel:
                return text
            time.sleep(0.03)
        return None

    def _clear_line(self):
        self._press("escape", 0)
        self._press("home", 0)
        self._press("home", 0)
        with interception.hold_key("shift"):
            self._press("end", 0)
        self._press("backspace", 0)
        time.sleep(0.05)

    def _retype_line(self, expected: str):
        from . import controller
        extra = int(getattr(config.cfg, "VERIFY_RETRY_EXTRA_MS", 100))
        for ch in expected:
            if controller.is_stopped():
                return
            self._press(ch, config.cfg.BASE_CHAR_DELAY_MS + extra)

    def _report(self, expected: str, actual: str):
        if self.on_correction is None:
            return
        try:
            self.on_correction(expected, actual)
        except Exception:
            pass

    def _verify_line(self):
        expected = self._line.rstrip()
        self._line = ""
        if not self.verify_lines or not expected:
            return
        if not self._guard_ok():
            return

        retries = max(0, int(getattr(config.cfg, "VERIFY_MAX_RETRIES", 2)))
        for attempt in range(retries + 1):
            actual = self._copy_line()
            if actual is None:
                # Clipboard unavailable; collapsing the selection keeps the
                # cursor at the end of the line.
                self._press("end", 0)
                return
            actual = actual.replace("\r\n", "\n").strip("\n").rstrip()
            if actual == expected:
                self._press("end", 0)
                return

            self.corrections += 1
            self._report(expected, actual)
            if attempt >= retries:
                self._press("end", 0)
                return
            self._clear_line()
            self._retype_line(expected)