"""剪贴板测试：Windows 下验证 Unicode 内容及进程退出后的持久化。"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
import unittest
from ctypes import wintypes
from pathlib import Path

from encode_tool.clipboard import ClipboardError, copy_text

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def read_windows_clipboard() -> str:
    CF_UNICODETEXT = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        raise OSError("无法打开剪贴板")
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            raise OSError("无法锁定剪贴板内存")
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


@unittest.skipUnless(sys.platform == "win32", "Windows 专用剪贴板测试")
class TestWindowsClipboard(unittest.TestCase):
    def test_copy_unicode_multiline(self):
        text = "中文 Unicode ✓\r\n第二行\tTab ==\n尾行"
        copy_text(None, text)
        self.assertEqual(read_windows_clipboard(), text)

    def test_copy_is_kept_after_process_exit(self):
        text = "进程退出后仍保留：中文 = 1234567890"
        code = f"from encode_tool.clipboard import copy_text;copy_text(None, {text!r})"
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=PROJECT_ROOT,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertEqual(read_windows_clipboard(), text)

    def test_copy_requires_string(self):
        with self.assertRaises(TypeError):
            copy_text(None, b"bytes")  # type: ignore[arg-type]

    def test_clipboard_error_is_exception(self):
        self.assertTrue(issubclass(ClipboardError, Exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
