import random
import time

import interception

try:
    from interception.exceptions import UnknownKeyError
except Exception:  # pragma: no cover - older driver builds
    class UnknownKeyError(LookupError):
        pass

from . import clipboard, config, textsafe
from .drunken import DrunkenTypist
from .ergonomics import Ergonomics, base_delay_ms


class Typer:
    """Types source text through Interception and verifies what landed.

    A `MouseController` may be supplied so thinking pauses can include a small
    wheel scroll, `verify_lines` checks every finished line against the source
    (defeating auto-complete / auto-bracket interference) and `drunken` adds
    occasional human typos that are corrected right after the word.
    """

    def __init__(self, mouse=None, verify_lines=None, guard=None, on_correction=None,
                 drunken=None, on_mistake=None, ergonomics=None):
        self.word_len = 0
        self.words_since_think = 0
        self.mouse = mouse
        self.guard = guard
        self.on_correction = on_correction
        self.on_mistake = on_mistake
        if verify_lines is None:
            verify_lines = bool(getattr(config.cfg, "VERIFY_TYPED_LINES", True))
        self.verify_lines = verify_lines
        self.drunken = DrunkenTypist() if drunken is None else drunken
        self.ergonomics = Ergonomics() if ergonomics is None else ergonomics
        self.corrections = 0
        self.mistakes = 0
        self.words = 0
        self.skips = 0
        self.last_skip = ""
        self._line = ""
        self._last_key = None
        # The editor may have auto-indented the blank line after Enter. The
        # next line is selected and replaced by the source text so we keep the
        # source indentation instead of doubling it.
        self._line_start = False

    def _skip(self, char: str):
        self.skips += 1
        self.last_skip = char

    def _press(self, key: str, delay_ms: int) -> bool:
        # Pause *before* the key so the computed delay belongs to the reach
        # from the previous key to this one (a9 is slower than ai).
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        try:
            interception.key_down(key, delay=0)
            interception.key_up(key, delay=0)
        except UnknownKeyError:
            # The source is normally sanitised before it reaches the Typer,
            # but never let one bad character abort a whole session.
            self._skip(key)
            return False
        return True

    def goto_home(self):
        """Put the caret at the start of the document (Ctrl+Home)."""
        with interception.hold_key("ctrl"):
            self._press("home", 0)

    def goto_end(self):
        """Put the caret at the end of the document (Ctrl+End)."""
        with interception.hold_key("ctrl"):
            self._press("end", 0)

    def _legacy_char_delay(self, position: int) -> int:
        """Flat WPM rhythm used when ergonomic timing is disabled."""
        delay_ms = base_delay_ms(config.cfg)
        delay_ms *= random.uniform(0.88, 1.12)
        return max(10, int(round(delay_ms)))

    def _select_current_line(self):
        """Select the editor's current line so the next key replaces it."""
        self._press("home", 0)
        self._press("home", 0)
        with interception.hold_key("shift"):
            self._press("end", 0)
        # Home/End break the physical key chain just like line verification.
        self._last_key = None

    def _begin_line(self):
        if not self._line_start:
            return
        self._select_current_line()
        self._line_start = False

    def _char_delay(self, char: str, position: int, word_length: int) -> int:
        """Delay after `char`, using hand travel when ergonomics is enabled."""
        if self.ergonomics is not None:
            delay = self.ergonomics.delay(self._last_key, char, position, word_length)
            if delay is not None:
                return delay
        return self._legacy_char_delay(position)

    def _think(self):
        cfg = config.cfg
        delay = random.randint(cfg.THINK_PAUSE_MIN_MS, cfg.THINK_PAUSE_MAX_MS)
        if not self._sleep_ms(delay):
            return
        if self.mouse is not None:
            self.mouse.thinking_scroll()

    def _sleep_ms(self, delay_ms) -> bool:
        """Sleep while staying responsive to Stop/Pause. Returns False if stopped."""
        from . import controller
        remaining = max(0.0, float(delay_ms)) / 1000.0
        last = time.monotonic()
        while remaining > 0:
            if controller.is_stopped():
                return False
            controller.wait_while_paused()
            if controller.is_stopped():
                return False
            now = time.monotonic()
            remaining -= now - last
            last = now
            if remaining > 0:
                time.sleep(min(0.02, remaining))
        return True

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
            if ch not in " \n\t":
                if textsafe.is_supported(ch):
                    self._begin_line()
                    word += ch
                else:
                    self._skip(ch)
                continue
            self._begin_line()
            if word:
                self._type_word(word)
                if controller.is_stopped():
                    return
                word = ""
                self._word_finished()
            if ch == "\t":
                for _ in range(cfg.TAB_SPACES):
                    self._line += " "
                    self._press(" ", self._char_delay(" ", 1, 1))
                    self._last_key = " "
            elif ch == " ":
                self._line += " "
                self._press(" ", self._char_delay(" ", 1, 1))
                self._last_key = " "
            else:
                self._verify_line()
                self._press("\n", self._char_delay("\n", 1, 1))
                self._last_key = "\n"
                self._line_start = True
                if not self._sleep_ms(getattr(cfg, "NEWLINE_DELAY_MS", 50)):
                    return
        if word:
            self._type_word(word)
            if not controller.is_stopped():
                self._word_finished()

    def _type_run(self, text: str, extra_ms: int = 0) -> str:
        """Type a run of characters, returning the part actually accepted."""
        from . import controller
        typed = []
        for position, ch in enumerate(text, start=1):
            if controller.is_stopped():
                return "".join(typed)
            controller.wait_while_paused()
            if controller.is_stopped():
                return "".join(typed)
            if not textsafe.is_supported(ch):
                self._skip(ch)
                continue
            if self._press(ch, self._char_delay(ch, position, len(text)) + extra_ms):
                typed.append(ch)
                self._last_key = ch
        return "".join(typed)

    def _type_word(self, word: str):
        """Type one word, sometimes with a typo that is fixed right after it."""
        from . import controller
        cfg = config.cfg
        self.ergonomics.begin_word(word)
        plan = self.drunken.plan(word) if self.drunken is not None else None
        if plan is None:
            typed = self._type_run(word)
            if controller.is_stopped():
                return
            self._line += typed
            if typed:
                self.words += 1
            self.ergonomics.end_word(typed or word)
            return

        # Finish the word the wrong way, realise it, then delete and retype it.
        wrong = self._type_run(plan.text)
        if controller.is_stopped():
            return
        notice = max(0, int(getattr(cfg, "DRUNKEN_PAUSE_MS", 350)))
        notice = int(notice * random.uniform(0.6, 1.5))
        if not self._sleep_ms(notice):
            return
        for _ in wrong:
            if controller.is_stopped():
                return
            controller.wait_while_paused()
            if controller.is_stopped():
                return
            self._press("backspace", self._char_delay("\b", 1, 1))
            self._last_key = "\b"
        extra = max(0, int(getattr(cfg, "DRUNKEN_RETYPE_EXTRA_MS", 45)))
        typed = self._type_run(word, extra_ms=extra)
        if controller.is_stopped():
            return
        self._line += typed
        if typed:
            self.words += 1
        self.ergonomics.end_word(typed or word)

        if wrong:
            self.mistakes += 1
            if self.on_mistake is not None:
                try:
                    self.on_mistake(word, plan.text)
                except Exception:
                    pass

    def flush(self):
        """Verify the trailing line and clean auto-inserted whitespace."""
        from . import controller
        if controller.is_stopped():
            return
        had_pending = bool(self._line.strip())
        self._verify_line()
        if had_pending or not self.verify_lines or not self._guard_ok():
            return
        # Nothing was typed on the current line, so anything there was
        # auto-inserted after the last newline. Remove it only when the copy
        # shows content; an empty selection must not delete the newline.
        self._clear_auto_line()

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

    def _clear_auto_line(self):
        """Delete auto-indent/auto-complete on a line we have not typed into."""
        actual = self._copy_line()
        if actual is None:
            self._press("end", 0)
            return
        if actual:
            # The Home..End selection is still active, so Delete removes the
            # editor's insertion without touching the surrounding newlines.
            self._press("delete", 0)
        else:
            self._press("end", 0)
        self._last_key = None

    def _clear_line(self):
        self._press("escape", 0)
        # Reuse the copy check so an already-empty line does not delete the
        # newline before it; only selectable content is removed.
        self._clear_auto_line()
        time.sleep(0.05)

    def _retype_line(self, expected: str):
        from . import controller
        extra = int(getattr(config.cfg, "VERIFY_RETRY_EXTRA_MS", 100))
        delay = int(round(base_delay_ms(config.cfg))) + extra
        for ch in expected:
            if controller.is_stopped():
                return
            if not textsafe.is_supported(ch):
                self._skip(ch)
                continue
            if self._press(ch, delay):
                self._last_key = ch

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

        # Home/End/Ctrl+C break the physical chain; the next real character
        # should start from a neutral position unless a line is retyped.
        self._last_key = None
        # Let the editor finish processing the last character before copying.
        if not self._sleep_ms(50):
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