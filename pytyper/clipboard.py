"""Minimal Win32 clipboard helpers used to verify typed lines."""

import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.argtypes = []
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = wintypes.BOOL
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL


def get_text(timeout: float = 0.8):
    """Return the clipboard text, or None when it could not be read."""
    deadline = time.monotonic() + timeout
    while True:
        if _user32.OpenClipboard(None):
            try:
                handle = _user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return ""
                pointer = _kernel32.GlobalLock(handle)
                if not pointer:
                    return None
                try:
                    return ctypes.wstring_at(pointer)
                finally:
                    _kernel32.GlobalUnlock(handle)
            finally:
                _user32.CloseClipboard()
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.04)


def set_text(text: str, timeout: float = 0.4) -> bool:
    """Replace the clipboard text. Used to detect stale copies."""
    buffer = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(buffer)
    deadline = time.monotonic() + timeout
    while True:
        if _user32.OpenClipboard(None):
            try:
                if not _user32.EmptyClipboard():
                    return False
                handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
                if not handle:
                    return False
                pointer = _kernel32.GlobalLock(handle)
                if not pointer:
                    _kernel32.GlobalFree(handle)
                    return False
                ctypes.memmove(pointer, ctypes.addressof(buffer), size)
                _kernel32.GlobalUnlock(handle)
                if not _user32.SetClipboardData(CF_UNICODETEXT, handle):
                    _kernel32.GlobalFree(handle)
                    return False
                return True
            finally:
                _user32.CloseClipboard()
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.04)

