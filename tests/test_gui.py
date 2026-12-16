"""图形界面自动化测试：通过直接驱动控件验证交互、弹窗与文件线程。"""

from __future__ import annotations

import base64
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from encode_tool.clipboard import ClipboardError
from encode_tool.core import MAX_BASE64_FILE_BYTES
from encode_tool.gui import TEXT_OPERATIONS, EncodeHashToolApp, MessageDialog


class GuiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="encodehash_gui_")
        self.tmp_path = Path(self._tmp.name)
        self.app = EncodeHashToolApp()
        self.dialogs: list[tuple[str, str, str]] = []
        self.app.show_dialog = self._fake_dialog  # type: ignore[method-assign]
        self.app.update_idletasks()
        self.app.update()

    def tearDown(self):
        try:
            self.app._on_close()
        except Exception:
            pass
        self._tmp.cleanup()

    def _fake_dialog(self, title: str, message: str, kind: str = "info") -> None:
        self.dialogs.append((title, message, kind))

    def pump(self) -> None:
        self.app.update_idletasks()
        self.app.update()

    def enter_text(self, text: str) -> None:
        self.app.text_input.delete("1.0", "end")
        self.app.text_input.insert("1.0", text)
        self.pump()

    def set_operation(self, label: str) -> None:
        self.app.operation_menu.set(label)
        self.app._on_operation_changed(label)

    def run_text(self, label: str, text: str) -> None:
        self.set_operation(label)
        self.enter_text(text)
        self.app._run_text_operation()
        self.pump()

    def wait_file(self, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while self.app._busy and time.monotonic() < deadline:
            self.pump()
            time.sleep(0.005)
        self.pump()
        self.assertFalse(self.app._busy, "文件处理线程超时未完成")

    def select_file(self, path: Path) -> bool:
        result = self.app.select_file(path)
        self.pump()
        return result

    def run_file(self, key: str) -> None:
        self.app._run_file_operation(key)
        self.wait_file()

    def box_text(self) -> str:
        return self.app.result_box.get("1.0", "end-1c")


class TestInitialState(GuiTestCase):
    def test_initial_layout_and_controls(self):
        app = self.app
        self.assertEqual(app.operation_menu.get(), "Base64 编码")
        self.assertEqual(app.run_button.cget("text"), "开始编码")
        self.assertEqual(
            app.text_hint_label.cget("text"), TEXT_OPERATIONS["Base64 编码"]["hint"]
        )
        self.assertEqual(app.status_label.cget("text"), "等待处理")
        self.assertEqual(app.copy_button.cget("state"), "disabled")
        self.assertEqual(app.clear_result_button.cget("state"), "disabled")
        for button in app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "disabled")
        self.assertEqual(app.selected_file, None)
        self.assertEqual(app.result_text, "")
        self.assertEqual(app.result_box.winfo_manager(), "")
        self.assertEqual(app.empty_state.winfo_manager(), "grid")
        self.assertEqual(app.input_count_label.cget("text"), "0 字符 · 0 B")
        self.assertIn("Base64", app.text_hint_label.cget("text"))
        self.assertGreater(app.winfo_width(), 900)
        self.assertGreater(app.winfo_height(), 500)

    def test_operation_switch_updates_hint_and_button(self):
        hints = set()
        for label, operation in TEXT_OPERATIONS.items():
            with self.subTest(label=label):
                self.set_operation(label)
                self.pump()
                self.assertEqual(self.app.run_button.cget("text"), operation["action"])
                self.assertEqual(
                    self.app.text_hint_label.cget("text"), operation["hint"]
                )
                expected_input_label = {
                    "b64_decode": "输入 Base64 文本",
                    "b64url_decode": "输入 Base64URL 文本",
                }.get(operation["key"], "输入文本")
                self.assertEqual(
                    self.app.input_label.cget("text"), expected_input_label
                )
                hints.add(operation["hint"])
        self.assertEqual(len(hints), len(TEXT_OPERATIONS))

    def test_input_counter_tracks_characters_and_utf8_bytes(self):
        self.enter_text("你好A")
        self.assertEqual(self.app.input_count_label.cget("text"), "3 字符 · 7 B")
        self.app._clear_input()
        self.pump()
        self.assertEqual(self.app.input_count_label.cget("text"), "0 字符 · 0 B")
        self.assertEqual(self.app.text_input.get("1.0", "end-1c"), "")

    def test_close_via_window_protocol_from_event_loop(self):
        called = []

        def trigger():
            self.app.tk.call(self.app.protocol("WM_DELETE_WINDOW"))
            called.append(True)

        self.app.after(80, trigger)
        self.app.mainloop()
        self.assertEqual(called, [True])

    def test_modal_dialog_is_created_and_closed(self):
        dialog = MessageDialog(
            self.app,
            "格式错误",
            "包含非法字符“@”。",
            "error",
            ui_family=self.app._ui_family,
        )
        self.pump()
        self.assertTrue(dialog.winfo_exists())
        self.assertEqual(dialog.title(), "格式错误")
        self.assertEqual(dialog._confirm_button.cget("text"), "知道了")
        dialog._close()
        self.pump()
        self.assertFalse(dialog.winfo_exists())


class TestTextOperationsGui(GuiTestCase):
    def test_base64_encode_success_and_copy(self):
        text = "Base64 测试 =="
        expected = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.run_text("Base64 编码", text)
        app = self.app
        self.assertEqual(app.result_text, expected)
        self.assertEqual(self.box_text(), expected)
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertEqual(app.copy_button.cget("state"), "normal")
        self.assertEqual(app.clear_result_button.cget("state"), "normal")
        self.assertEqual(app.result_box.winfo_manager(), "grid")
        self.assertEqual(app.empty_state.winfo_manager(), "")
        self.assertIn("Base64 编码", app.meta_label.cget("text"))
        self.assertEqual(self.dialogs, [])
        self.assertTrue(expected.endswith("=="))

        app._copy_result()
        self.pump()
        self.assertEqual(app.clipboard_get(), expected)
        self.assertEqual(app.copy_button.cget("text"), "已复制 ✓")
        app._end_copy_feedback()
        self.assertEqual(app.copy_button.cget("text"), "复制结果")

    def test_base64_decode_accepts_missing_and_partial_padding(self):
        text = "你好="
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        self.assertTrue(encoded.endswith("=="))
        for variant in (encoded, encoded.rstrip("="), encoded[:-1]):
            with self.subTest(variant=variant):
                self.run_text("Base64 解码", variant)
                self.assertEqual(self.app.result_text, text)
                self.assertEqual(self.app.status_label.cget("text"), "成功")
                self.assertEqual(self.app.copy_button.cget("state"), "normal")
        self.assertEqual(self.dialogs, [])

    def test_base64url_encode_and_decode_variants(self):
        # “🚀文😀”的 UTF-8 Base64 同时包含 +、/ 和末尾 =，适合验证 URL 安全变体。
        text = "🚀文😀"
        expected_url = "8J-agOaWh_CfmIA"
        self.run_text("Base64 编码", text)
        standard = self.app.result_text
        self.assertEqual(standard, "8J+agOaWh/CfmIA=")
        self.assertIn("+", standard)
        self.assertIn("/", standard)
        self.assertTrue(standard.endswith("="))

        self.run_text("Base64URL 编码", text)
        url_form = self.app.result_text
        self.assertEqual(url_form, expected_url)
        self.assertNotIn("=", url_form)
        self.assertNotIn("+", url_form)
        self.assertNotIn("/", url_form)
        self.assertIn("-", url_form)
        self.assertIn("_", url_form)

        for variant in (url_form, url_form + "="):
            with self.subTest(variant=variant):
                self.run_text("Base64URL 解码", variant)
                self.assertEqual(self.app.result_text, text)
                self.assertEqual(self.app.status_label.cget("text"), "成功")
        self.assertEqual(self.dialogs, [])

    def test_hash_operations_md5_and_sha256(self):
        text = "哈希测试 abc =="
        raw = text.encode("utf-8")
        for label, algorithm in (("MD5", "md5"), ("SHA256", "sha256")):
            with self.subTest(label=label):
                self.run_text(label, text)
                expected = hashlib.new(algorithm, raw).hexdigest()
                self.assertEqual(self.app.result_text, expected)
                self.assertEqual(self.box_text(), expected)
                self.assertEqual(self.app.status_label.cget("text"), "成功")
                self.assertEqual(self.app.copy_button.cget("state"), "normal")
                self.assertRegex(expected, r"^[0-9a-f]+$")
                self.assertIn(label, self.app.meta_label.cget("text"))
        self.assertEqual(self.dialogs, [])

    def test_empty_input_is_rejected_with_notice(self):
        for label, text, expected_message in (
            ("Base64 编码", "", "请输入需要处理的文本"),
            ("MD5", "", "请输入需要处理的文本"),
            ("Base64 解码", "", "请输入需要解码"),
            ("Base64 解码", "  \n\t", "请输入需要解码"),
            ("Base64URL 解码", "   ", "请输入需要解码的 Base64URL"),
        ):
            with self.subTest(label=label, text=text):
                self.dialogs.clear()
                self.run_text(label, text)
                self.assertEqual(len(self.dialogs), 1)
                self.assertEqual(self.dialogs[0][0], "提示")
                self.assertIn(expected_message, self.dialogs[0][1])
                self.assertEqual(self.app._result_state, "idle")
                self.assertEqual(self.app.copy_button.cget("state"), "disabled")
                self.assertEqual(self.app.status_label.cget("text"), "等待处理")

    def test_whitespace_is_valid_text_for_encoding_and_hashing(self):
        self.run_text("Base64 编码", " ")
        self.assertEqual(self.app.result_text, "IA==")
        self.run_text("MD5", " ")
        self.assertEqual(self.app.result_text, hashlib.md5(b" ").hexdigest())

    def test_invalid_base64_shows_format_error_dialog(self):
        self.run_text("Base64 解码", "QU@JD")
        self.assertEqual(len(self.dialogs), 1)
        title, message, kind = self.dialogs[0]
        self.assertEqual(title, "格式错误")
        self.assertEqual(kind, "error")
        self.assertIn("非法字符“@”", message)
        self.assertIn("当前处理方式是「Base64 解码」", message)
        self.assertIn("切换为「Base64 编码」", message)
        self.assertEqual(self.app.input_label.cget("text"), "输入 Base64 文本")
        self.assertEqual(self.app.status_label.cget("text"), "失败")
        self.assertEqual(self.app.copy_button.cget("state"), "disabled")
        self.assertEqual(self.app.clear_result_button.cget("state"), "normal")
        self.assertEqual(self.app.result_text, "")
        self.assertIn("格式错误", self.box_text())
        self.assertIn("切换为「Base64 编码」", self.box_text())
        self.assertEqual(self.app.result_box.winfo_manager(), "grid")

    def test_invalid_base64url_shows_format_error_dialog(self):
        self.run_text("Base64URL 解码", "+/8=")
        self.assertEqual(self.dialogs[-1][0], "格式错误")
        self.assertIn("Base64URL", self.dialogs[-1][1])
        self.assertIn("当前处理方式是「Base64URL 解码」", self.dialogs[-1][1])
        self.assertIn("切换为「Base64URL 编码」", self.dialogs[-1][1])
        self.assertEqual(self.app.input_label.cget("text"), "输入 Base64URL 文本")
        self.assertEqual(self.app.status_label.cget("text"), "失败")

    def test_plain_chinese_in_decode_mode_gets_mode_guidance(self):
        # 用户反馈场景：在“Base64 解码”模式输入普通中文“林”。
        self.run_text("Base64 解码", "林")
        self.assertEqual(len(self.dialogs), 1)
        title, message, kind = self.dialogs[0]
        self.assertEqual(title, "格式错误")
        self.assertEqual(kind, "error")
        self.assertIn("非法字符“林”", message)
        self.assertIn("当前处理方式是「Base64 解码」", message)
        self.assertIn("切换为「Base64 编码」", message)
        self.assertEqual(self.app.input_label.cget("text"), "输入 Base64 文本")
        self.assertEqual(self.app.status_label.cget("text"), "失败")
        self.assertEqual(self.app.result_text, "")

        # 切换到编码模式后，同一段文本可以正常编码。
        self.run_text("Base64 编码", "林")
        self.assertEqual(self.app.result_text, "5p6X")
        self.assertEqual(self.box_text(), "5p6X")
        self.assertEqual(self.app.status_label.cget("text"), "成功")
        self.assertEqual(self.app.copy_button.cget("state"), "normal")

    def test_bad_length_and_padding_show_format_error(self):
        for value in ("A", "QUJD=", "====", "Zg===="):
            with self.subTest(value=value):
                self.dialogs.clear()
                self.run_text("Base64 解码", value)
                self.assertEqual(self.dialogs[-1][0], "格式错误")
                self.assertEqual(self.app.status_label.cget("text"), "失败")

    def test_non_utf8_payload_shows_decode_error_dialog(self):
        encoded = base64.b64encode(b"\xff\xfe\x00").decode("ascii")
        self.run_text("Base64 解码", encoded.rstrip("="))
        self.assertEqual(len(self.dialogs), 1)
        title, message, kind = self.dialogs[0]
        self.assertEqual(title, "解码失败")
        self.assertEqual(kind, "error")
        self.assertIn("UTF-8", message)
        self.assertEqual(self.app.status_label.cget("text"), "失败")
        self.assertEqual(self.app.copy_button.cget("state"), "disabled")

    def test_unexpected_text_error_is_handled(self):
        with mock.patch(
            "encode_tool.gui.encode_base64_text", side_effect=RuntimeError("boom")
        ):
            self.run_text("Base64 编码", "abc")
        self.assertEqual(self.dialogs[-1][0], "处理失败")
        self.assertIn("RuntimeError", self.dialogs[-1][1])
        self.assertEqual(self.app.status_label.cget("text"), "失败")

    def test_clear_result_returns_to_empty_state(self):
        self.run_text("MD5", "abc")
        self.assertEqual(self.app.copy_button.cget("state"), "normal")
        self.app._clear_result()
        self.pump()
        self.assertEqual(self.app.result_text, "")
        self.assertEqual(self.app._result_state, "idle")
        self.assertEqual(self.app.status_label.cget("text"), "等待处理")
        self.assertEqual(self.app.copy_button.cget("state"), "disabled")
        self.assertEqual(self.app.clear_result_button.cget("state"), "disabled")
        self.assertEqual(self.app.result_box.winfo_manager(), "")
        self.assertEqual(self.app.empty_state.winfo_manager(), "grid")
        self.assertIn("开始一次处理", self.app.meta_label.cget("text"))

    def test_copy_failure_shows_dialog(self):
        self.run_text("MD5", "abc")
        with mock.patch(
            "encode_tool.gui.copy_text",
            side_effect=ClipboardError("写入系统剪贴板失败，请稍后重试。"),
        ):
            self.app._copy_result()
            self.pump()
        self.assertEqual(self.dialogs[-1][0], "复制失败")
        self.assertIn("剪贴板", self.dialogs[-1][1])
        self.assertEqual(self.app.copy_button.cget("text"), "复制结果")


class TestFileOperationsGui(GuiTestCase):
    def _make_file(self, data: bytes, name: str = "sample.bin") -> Path:
        path = self.tmp_path / name
        path.write_bytes(data)
        return path

    def test_select_file_enables_actions_and_shows_info(self):
        data = b"hello file"
        path = self._make_file(data, "示例 文件.bin")
        self.assertTrue(self.select_file(path))
        app = self.app
        self.assertIsNotNone(app.selected_file)
        self.assertEqual(app.selected_file.name, "示例 文件.bin")
        self.assertEqual(app.selected_file.size, len(data))
        self.assertEqual(app.file_name_label.cget("text"), "示例 文件.bin")
        self.assertIn("示例 文件.bin", app.file_path_label.cget("text"))
        self.assertIn("10 B · 可转 Base64", app.file_status_label.cget("text"))
        for button in app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "normal")
        self.assertEqual(self.dialogs, [])

    def test_file_md5_sha256_and_base64(self):
        # GUI 测试用小文件即可；64 KB 分段读取与 5 MB 边界由核心测试覆盖。
        data = bytes(range(256)) * 3 + b"tail="  # 非 3 倍数长度，Base64 以 = 结尾
        path = self._make_file(data, "data (1).bin")
        self.assertTrue(self.select_file(path))
        app = self.app

        expected_md5 = hashlib.md5(data).hexdigest()
        self.run_file("md5")
        self.assertEqual(app.result_text, expected_md5)
        self.assertEqual(self.box_text(), expected_md5)
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertEqual(app.copy_button.cget("state"), "normal")
        self.assertEqual(app.clear_result_button.cget("state"), "normal")
        self.assertIn("文件 MD5", app.meta_label.cget("text"))
        self.assertEqual(app.file_progress_bar.get(), 1.0)
        self.assertIn("处理完成", app.file_status_label.cget("text"))
        self.assertEqual(self.dialogs, [])

        app._copy_result()
        self.pump()
        self.assertEqual(app.clipboard_get(), expected_md5)

        expected_sha = hashlib.sha256(data).hexdigest()
        self.run_file("sha256")
        self.assertEqual(app.result_text, expected_sha)
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertIn("文件 SHA256", app.meta_label.cget("text"))

        expected_b64 = base64.b64encode(data).decode("ascii")
        self.run_file("base64")
        self.assertEqual(app.result_text, expected_b64)
        self.assertEqual(self.box_text(), expected_b64)
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertIn("文件转 Base64", app.meta_label.cget("text"))
        self.assertIn("=", expected_b64[-2:])
        self.assertEqual(base64.b64decode(app.result_text, validate=True), data)
        self.assertEqual(self.dialogs, [])

    def test_file_busy_state_and_progress(self):
        path = self._make_file(b"x" * 300_000, "large.bin")
        self.assertTrue(self.select_file(path))
        app = self.app
        app._run_file_operation("sha256")
        # 紧接调用后线程可能已完成，但结果轮询前界面应处于禁用状态。
        self.assertTrue(app._busy)
        self.assertEqual(app.run_button.cget("state"), "disabled")
        self.assertEqual(app.operation_menu.cget("state"), "disabled")
        self.assertEqual(app.choose_file_button.cget("state"), "disabled")
        self.assertEqual(app.copy_button.cget("state"), "disabled")
        self.assertEqual(app.clear_result_button.cget("state"), "disabled")
        for button in app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "disabled")
        self.assertEqual(app.status_label.cget("text"), "处理中")
        self.assertEqual(app._result_state, "working")
        self.wait_file()
        self.assertFalse(app._busy)
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertEqual(app.run_button.cget("state"), "normal")
        for button in app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "normal")
        self.assertEqual(app.file_progress_bar.get(), 1.0)

    def test_empty_file_hashes_work_and_base64_is_empty(self):
        path = self._make_file(b"", "empty.bin")
        self.assertTrue(self.select_file(path))
        app = self.app
        self.run_file("base64")
        self.assertEqual(app.result_text, "")
        self.assertEqual(app.status_label.cget("text"), "成功")
        self.assertEqual(app.copy_button.cget("state"), "disabled")
        self.assertEqual(app.clear_result_button.cget("state"), "normal")
        self.assertIn("空文件", self.box_text())
        self.assertEqual(app.file_progress_bar.get(), 1.0)

        self.run_file("md5")
        self.assertEqual(app.result_text, "d41d8cd98f00b204e9800998ecf8427e")
        self.assertEqual(app.copy_button.cget("state"), "normal")
        self.run_file("sha256")
        self.assertEqual(
            app.result_text,
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_large_file_can_be_selected_but_base64_is_refused(self):
        big = self.tmp_path / "too-big.bin"
        with open(big, "wb") as stream:
            stream.truncate(MAX_BASE64_FILE_BYTES + 1)

        self.assertTrue(self.select_file(big))
        self.assertEqual(self.dialogs, [])
        self.assertEqual(self.app.selected_file.size, MAX_BASE64_FILE_BYTES + 1)
        self.assertIn("Base64 超限", self.app.file_status_label.cget("text"))
        for button in self.app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "normal")

        self.app._run_file_operation("base64")
        self.pump()
        self.assertFalse(self.app._busy)
        self.assertEqual(len(self.dialogs), 1)
        title, message, kind = self.dialogs[0]
        self.assertEqual(title, "文件超出 Base64 限制")
        self.assertEqual(kind, "error")
        self.assertIn(f"{MAX_BASE64_FILE_BYTES + 1:,}", message)
        self.assertIn("5 MB", message)
        self.assertIn("拒绝转换", message)
        self.assertIn("MD5 和 SHA256 不受此限制", message)
        self.assertEqual(self.app.result_text, "")
        self.assertEqual(self.app.status_label.cget("text"), "等待处理")
        self.assertEqual(self.app.file_progress_bar.get(), 0.0)

    def test_large_file_hash_works_beyond_base64_limit(self):
        size = MAX_BASE64_FILE_BYTES + 1
        big = self.tmp_path / "large-for-hash.bin"
        with open(big, "wb") as stream:
            stream.truncate(size)
        self.assertTrue(self.select_file(big))
        self.assertIn("Base64 超限", self.app.file_status_label.cget("text"))
        self.assertEqual(self.dialogs, [])

        self.run_file("sha256")
        expected = hashlib.sha256(b"\x00" * size).hexdigest()
        self.assertEqual(self.app.result_text, expected)
        self.assertEqual(self.box_text(), expected)
        self.assertEqual(self.app.status_label.cget("text"), "成功")
        self.assertEqual(self.app.copy_button.cget("state"), "normal")
        self.assertEqual(self.app.file_progress_bar.get(), 1.0)
        self.assertIn("处理完成", self.app.file_status_label.cget("text"))
        self.assertEqual(self.dialogs, [])

    def test_file_dialog_flow_accepts_large_file(self):
        big = self.tmp_path / "too-big2.bin"
        with open(big, "wb") as stream:
            stream.truncate(MAX_BASE64_FILE_BYTES + 1)
        with mock.patch(
            "encode_tool.gui.filedialog.askopenfilename", return_value=str(big)
        ) as chooser:
            self.app._choose_file()
            self.pump()
        chooser.assert_called_once()
        self.assertEqual(self.dialogs, [])
        self.assertIsNotNone(self.app.selected_file)
        self.assertEqual(self.app.selected_file.size, MAX_BASE64_FILE_BYTES + 1)
        self.assertIn("Base64 超限", self.app.file_status_label.cget("text"))
        self.assertEqual(self.app._result_state, "idle")
        for button in self.app.file_action_buttons.values():
            self.assertEqual(button.cget("state"), "normal")

    def test_file_dialog_cancel_changes_nothing(self):
        with mock.patch("encode_tool.gui.filedialog.askopenfilename", return_value=""):
            self.app._choose_file()
            self.pump()
        self.assertIsNone(self.app.selected_file)
        self.assertEqual(self.dialogs, [])

    def test_missing_file_selection_shows_read_error(self):
        missing = self.tmp_path / "不存在.bin"
        self.assertFalse(self.select_file(missing))
        title, message, kind = self.dialogs[-1]
        self.assertEqual(title, "文件读取失败")
        self.assertEqual(kind, "error")
        self.assertIn("找不到文件", message)
        self.assertIsNone(self.app.selected_file)

    def test_file_deleted_after_selection_shows_read_error_from_worker(self):
        path = self._make_file(b"abc", "gone.bin")
        self.assertTrue(self.select_file(path))
        path.unlink()
        self.run_file("md5")
        self.assertFalse(self.app._busy)
        self.assertEqual(self.dialogs[-1][0], "文件读取失败")
        self.assertIn("找不到文件", self.dialogs[-1][1])
        self.assertEqual(self.app.status_label.cget("text"), "失败")
        self.assertEqual(self.app.result_text, "")
        self.assertEqual(self.app.copy_button.cget("state"), "disabled")
        self.assertEqual(
            self.app.file_status_label.cget("text"), "处理失败，请查看提示"
        )
        self.assertEqual(self.app.run_button.cget("state"), "normal")
        self.assertEqual(self.app.file_progress_bar.get(), 0.0)
        self.assertEqual(self.app.clear_result_button.cget("state"), "normal")

    def test_file_actions_without_selection_are_blocked(self):
        self.app._run_file_operation("md5")
        self.pump()
        self.assertEqual(self.dialogs[-1][0], "提示")
        self.assertIn("请先选择", self.dialogs[-1][1])
        self.assertEqual(self.app.status_label.cget("text"), "等待处理")
        self.assertFalse(self.app._busy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
