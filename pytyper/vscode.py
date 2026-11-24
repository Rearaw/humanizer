"""VS Code detection, launch and window helpers used by the web interface."""

import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config

CREATE_NO_WINDOW = 0x08000000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_MAXIMIZE = 3
SW_RESTORE = 9
RETYPE_DIR = ".retype"

_CANDIDATE_CLIS = (
    r"%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd",
    r"%LOCALAPPDATA%\Programs\Microsoft VS Code Insiders\bin\code-insiders.cmd",
    r"%ProgramFiles%\Microsoft VS Code\bin\code.cmd",
    r"%ProgramFiles(x86)%\Microsoft VS Code\bin\code.cmd",
    r"%ProgramFiles%\Microsoft VS Code Insiders\bin\code-insiders.cmd",
)

_VSCODE_EXES = {"code.exe", "code - insiders.exe"}

# Editor features that silently rewrite what the typer sends. Disabled inside
# the .retype workspace so a typed line stays exactly as written.
EDITOR_SETTINGS = {
    "editor.quickSuggestions": {"other": False, "comments": False, "strings": False},
    "editor.suggestOnTriggerCharacters": False,
    "editor.acceptSuggestionOnEnter": "off",
    "editor.acceptSuggestionOnCommitCharacter": False,
    "editor.tabCompletion": "off",
    "editor.snippetSuggestions": "none",
    "editor.wordBasedSuggestions": "off",
    "editor.inlineSuggest.enabled": False,
    "editor.parameterHints.enabled": False,
    "editor.autoClosingBrackets": "never",
    "editor.autoClosingQuotes": "never",
    "editor.autoClosingOvertype": "never",
    "editor.autoClosingDelete": "never",
    "editor.autoSurround": "never",
    "editor.autoIndent": "none",
    "editor.formatOnType": False,
    "editor.formatOnPaste": False,
    "editor.formatOnSave": False,
    "editor.linkedEditing": False,
    "editor.hover.enabled": False,
    "editor.codeActionsOnSave": {},
    "editor.stickyScroll.enabled": False,
    "files.autoSave": "off",
}

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_applied_modes = set()


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", wt.DWORD)]


def _is_fullscreen(hwnd) -> bool:
    rect = _RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    monitor = _user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    if not monitor:
        return False
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return False
    target = info.rcMonitor
    return (abs(rect.left - target.left) <= 2 and abs(rect.top - target.top) <= 2
            and abs(rect.right - target.right) <= 2 and abs(rect.bottom - target.bottom) <= 2)


def find_cli():
    """Return the VS Code command line launcher, or None when it is not installed."""
    for name in ("code", "code-insiders"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in _CANDIDATE_CLIS:
        path = os.path.expandvars(candidate)
        if os.path.isfile(path):
            return path
    return None


def status():
    cli = find_cli()
    return {"installed": bool(cli), "cli": cli}


def write_editor_settings(retype_dir) -> Path:
    """Write .retype/.vscode/settings.json so the editor stops auto-completing."""
    folder = Path(retype_dir) / ".vscode"
    target = folder / "settings.json"
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(EDITOR_SETTINGS, indent=2) + "\n", encoding="utf-8")
    return target


def retype_file_for(source, workspace_root=None) -> Path:
    """Return the mirrored copy of `source` inside <workspace>/.retype.

    The copy keeps the same file name and relative path, so the opened editor
    looks exactly like the original source file.
    """
    source = Path(source).resolve()
    if workspace_root:
        root = Path(workspace_root).resolve()
        try:
            relative = source.relative_to(root)
        except ValueError:
            relative = Path(source.name)
        retype_dir = root / RETYPE_DIR
        target = retype_dir / relative
    else:
        retype_dir = source.parent
        target = source.with_name(f"{source.stem}.retype{source.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=True)
    try:
        write_editor_settings(retype_dir)
    except OSError:
        pass
    return target


def retype_root(path):
    """Return the .retype root that contains `path`, if any."""
    parts = Path(path).parts
    if RETYPE_DIR not in parts:
        return None
    index = parts.index(RETYPE_DIR)
    return Path(*parts[:index + 1])


def reset_retype_file(source, workspace_root=None) -> Path:
    """Create the mirrored copy (if needed) and truncate it for a fresh run."""
    target = retype_file_for(source, workspace_root)
    target.write_text("", encoding="utf-8")
    return target


def _window_hint(target):
    """Title prefix that identifies the VS Code window for `target`.

    Titles look like ``demo.py - .retype - Visual Studio Code``; matching only
    the file name would also hit unrelated windows that contain a same-named
    file elsewhere, so the containing folder is part of the hint.
    """
    if not target:
        return None
    path = Path(target)
    if path.is_file():
        root = retype_root(path)
        if root is not None:
            return f"{path.name} - {root.name}"
        return path.name
    return f"{path.name} - "


def _clean_title(title):
    return title.lstrip("\u25cf\u2022* \t").strip().lower()


def _cmd(command: str):
    subprocess.Popen(command, creationflags=CREATE_NO_WINDOW)


def _vscode_windows():
    windows = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def callback(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd):
            return True
        length = _user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        pid = wt.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        image = _process_image(pid.value)
        if image and os.path.basename(image).lower() in _VSCODE_EXES:
            buffer = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, buffer, length + 1)
            windows.append((hwnd, buffer.value))
        return True

    _user32.EnumWindows(callback, 0)
    return windows


def _process_image(pid: int):
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wt.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
        return None
    finally:
        _kernel32.CloseHandle(handle)


def find_window(target=None):
    """Find a VS Code window, preferring one whose title matches the target."""
    windows = _vscode_windows()
    if not windows:
        return None
    hint = _window_hint(target)
    if hint:
        needle = hint.lower()
        for hwnd, title in windows:
            if _clean_title(title).startswith(needle):
                return hwnd
        # Never fall back to an unrelated VS Code window: typing would go into
        # whatever file the user already had open.
        return None
    return windows[0][0]


def _prepare_window(hwnd):
    # Only un-minimize when actually iconic; SW_RESTORE would un-maximize a
    # maximized window. Always maximize so the editor fills the screen.
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, SW_RESTORE)
    _user32.ShowWindow(hwnd, SW_MAXIMIZE)


def _force_foreground(hwnd):
    _prepare_window(hwnd)
    foreground = _user32.GetForegroundWindow()
    current_thread = _kernel32.GetCurrentThreadId()
    foreground_thread = _user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = False
    if foreground_thread and foreground_thread != current_thread:
        attached = bool(_user32.AttachThreadInput(current_thread, foreground_thread, True))
    try:
        _user32.BringWindowToTop(hwnd)
        return bool(_user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            _user32.AttachThreadInput(current_thread, foreground_thread, False)


def is_foreground(hwnd) -> bool:
    """True when `hwnd` is the window currently receiving input."""
    return bool(hwnd) and _user32.GetForegroundWindow() == hwnd


def focus(target=None, timeout: float = 4.0) -> int:
    """Bring the matching VS Code window to the foreground and maximize it."""
    end = time.monotonic() + timeout
    while True:
        hwnd = find_window(target)
        if hwnd:
            _force_foreground(hwnd)
            return hwnd
        if time.monotonic() >= end:
            return 0
        time.sleep(0.2)


def apply_window_mode(mode=None, target=None) -> bool:
    """Switch the focused VS Code window into Zen mode or full screen.

    Uses VS Code's own shortcuts (Ctrl+K Z / F11) through Interception, and
    remembers which windows were already switched so repeated starts do not
    toggle the mode back off.
    """
    mode = (mode if mode is not None else getattr(config.cfg, "VSCODE_WINDOW_MODE", "zen"))
    mode = (mode or "off").strip().lower()
    if mode == "off":
        return True

    hwnd = find_window(target)
    if not hwnd:
        return False

    deadline = time.monotonic() + 1.2
    while _user32.GetForegroundWindow() != hwnd:
        if time.monotonic() >= deadline:
            return False
        _force_foreground(hwnd)
        time.sleep(0.15)

    key = (int(hwnd), mode)
    if key in _applied_modes:
        return True
    if mode == "fullscreen" and _is_fullscreen(hwnd):
        _applied_modes.add(key)
        return True

    try:
        import interception
        from . import devices
    except ImportError:
        return False

    try:
        # The global Interception context defaults to device 1, which is not
        # necessarily a real keyboard; make sure the shortcuts are delivered.
        devices.configure()
    except Exception:
        return False

    try:
        time.sleep(0.5)
        if mode == "zen":
            with interception.hold_key("ctrl"):
                interception.press("k")
            time.sleep(0.08)
            interception.press("z")
        elif mode == "fullscreen":
            interception.press("f11")
        else:
            return False
    except Exception:
        return False

    _applied_modes.add(key)
    time.sleep(0.5)
    return True


def _focus_after_startup(target=None, delay: float = 2.0):
    def run():
        focus(target, timeout=6.0)

    timer = threading.Timer(delay, run)
    timer.daemon = True
    timer.start()


def open_path(path, create_file: bool = False, workspace_root=None, reuse: bool = False,
              schedule_focus: bool = True):
    """Open a folder or file in VS Code, creating a mirrored retype copy."""
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(str(path))

    source_file = path if path.is_file() else None
    target_file = None
    if create_file:
        if source_file is None:
            raise ValueError("Select a file to create its retype copy.")
        target_file = retype_file_for(source_file, workspace_root)

    opened_file = target_file or source_file
    if opened_file is not None:
        folder = retype_root(opened_file) or opened_file.parent
        extra = f' -g "{opened_file}:1"'
    else:
        folder = path
        extra = ""

    cli = find_cli()
    if cli:
        # `-n` opens a fresh window (single-file start); `-r` reuses the last
        # active window so a queue can switch files inside one editor window.
        window_flag = "-r" if reuse else "-n"
        command = (
            f'cmd /c cd /d "{folder}" && "{cli}" {window_flag} '
            f'--disable-workspace-trust "{folder}"{extra}'
        )
        _cmd(command)
        if schedule_focus:
            _focus_after_startup(opened_file)
        return {
            "opened_with": "vscode",
            "folder": str(folder),
            "file": str(opened_file) if opened_file else None,
            "window_hint": _window_hint(opened_file),
            "command": command,
        }

    if opened_file is not None:
        subprocess.Popen(f'explorer /select,"{opened_file}"', creationflags=CREATE_NO_WINDOW)
    else:
        os.startfile(str(folder))  # noqa: S606 - intentional shell open

    return {
        "opened_with": "explorer",
        "folder": str(folder),
        "file": str(opened_file) if opened_file else None,
        "window_hint": _window_hint(opened_file),
        "command": None,
    }
