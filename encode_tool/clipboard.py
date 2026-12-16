"""系统剪贴板写入工具。

Windows 下通过 Win32 API 写入 CF_UNICODETEXT，使复制的内容在程序关闭后
仍然保留；其他平台退回 Tk 自带剪贴板实现。
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any


class ClipboardError(Exception):
    """剪贴板写入失败。message 可直接展示给用户。"""


def copy_text(widget: Any, text: str) -> None:
    """把文本写入系统剪贴板，失败时抛出 ClipboardError。"""

    if not isinstance(text, str):
        raise TypeError("text must be str")
    if sys.platform == "win32":
        last_error: OSError | None = None
        for _ in range(6):
            try:
                _copy_windows(text)
                return
            except OSError as exc:
                last_error = exc
                time.sleep(0.03)
        raise ClipboardError("写入系统剪贴板失败，请稍后重试。") from last_error

    try:
        widget.clipboard_clear()
        widget.clipboard_append(text)
        widget.update_idletasks()
    except Exception as exc:  # Tk 在剪贴板被占用时会抛出 TclError
        raise ClipboardError("写入系统剪贴板失败，请稍后重试。") from exc


def _copy_windows(text: str) -> None:
    """使用 Win32 API 把 Unicode 文本写入剪贴板；内容在进程退出后仍保留。"""

    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    data = text.encode("utf-16-le") + b"\x00\x00"
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())

        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())

        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            error = ctypes.get_last_error()
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(error)
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)

        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            error = ctypes.get_last_error()
            kernel32.GlobalFree(handle)
            raise ctypes.WinError(error)
        # SetClipboardData 成功后内存所有权归系统，不能在这里 GlobalFree。
    finally:
        user32.CloseClipboard()
