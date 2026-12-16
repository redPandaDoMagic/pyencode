"""CustomTkinter 图形界面。

只提供桌面窗口，不解析命令行参数，也不输出控制台内容。
"""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog
from typing import Any, Optional

import customtkinter as ctk

from .clipboard import ClipboardError, copy_text
from .core import (
    MAX_BASE64_FILE_BYTES,
    Base64FormatError,
    EncodeHashError,
    FileInfo,
    FileReadError,
    FileTooLargeError,
    TextDecodingError,
    TextEncodingError,
    decode_base64_text,
    decode_base64url_text,
    encode_base64_text,
    encode_base64url_text,
    encode_file_base64,
    format_file_size,
    hash_file,
    hash_text,
    inspect_file,
)

WINDOW_WIDTH = 1180
WINDOW_HEIGHT = 820
MIN_WIDTH = 1024
MIN_HEIGHT = 620
APP_TITLE = "编解码与哈希工具"


class C:
    """界面配色：暖白纸感底色 + 墨绿主色。"""

    BG = "#F4F2EC"
    CARD = "#FFFFFF"
    CARD_BORDER = "#E6E2D9"
    TEXT = "#1B241F"
    BODY = "#4B5751"
    MUTED = "#717C76"
    FAINT = "#9AA39E"
    ACCENT = "#1C6B5B"
    ACCENT_HOVER = "#155647"
    ACCENT_DISABLED = "#A8C4BA"
    ACCENT_SOFT = "#E5EFEA"
    ACCENT_SOFT_HOVER = "#D7E7E0"
    FIELD = "#F7F6F2"
    FIELD_BORDER = "#DFDBD1"
    BUTTON_SOFT = "#F0EEE8"
    BUTTON_SOFT_HOVER = "#E7E4DB"
    DISABLED_TEXT = "#ADA99F"
    SUCCESS = "#1E7B5F"
    SUCCESS_HOVER = "#18664E"
    SUCCESS_BG = "#E5F2EC"
    WARN = "#956517"
    WARN_BG = "#FAF1DF"
    ERROR = "#B44037"
    ERROR_HOVER = "#99352D"
    ERROR_BG = "#FAEAE8"
    TRACK = "#ECE9E1"
    SCROLLBAR = "#D6D2C8"
    SCROLLBAR_HOVER = "#BAB6AB"
    SELECT_BG = "#CFE2DA"


TEXT_OPERATIONS: dict[str, dict[str, str]] = {
    "Base64 编码": {
        "key": "b64_encode",
        "hint": "输出标准 Base64，保留末尾“=”填充。",
        "action": "开始编码",
    },
    "Base64 解码": {
        "key": "b64_decode",
        "hint": "输入 Base64 字符串；自动兼容末尾“=”的省略与缺失。",
        "action": "开始解码",
    },
    "Base64URL 编码": {
        "key": "b64url_encode",
        "hint": "“+ /”替换为“- _”，并去除末尾填充“=”。",
        "action": "开始编码",
    },
    "Base64URL 解码": {
        "key": "b64url_decode",
        "hint": "输入 Base64URL 字符串；自动补全“=”并严格校验。",
        "action": "开始解码",
    },
    "MD5": {
        "key": "md5",
        "hint": "对 UTF-8 字节计算 MD5，输出小写十六进制。",
        "action": "计算 MD5",
    },
    "SHA256": {
        "key": "sha256",
        "hint": "对 UTF-8 字节计算 SHA256，输出小写十六进制。",
        "action": "计算 SHA256",
    },
}

FILE_OPERATIONS = {
    "md5": "文件 MD5",
    "sha256": "文件 SHA256",
    "base64": "文件转 Base64",
}


def _enable_windows_dpi_awareness() -> None:
    """在创建任何 Tk 窗口之前声明 DPI 感知。

    CustomTkinter 会在窗口基类初始化时才调用 SetProcessDpiAwareness；
    打包为 EXE 后，此时 Tk 已经创建了根窗口，可能导致窗口尺寸与控件
    缩放不一致。提前调用可让源码运行与单文件 EXE 的行为保持一致。
    """

    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _elide(text: str, font: tkfont.Font, max_width: float, mode: str = "tail") -> str:
    """按实际字体宽度截断文本；mode='tail' 保留尾部，mode='middle' 保留首尾。"""

    if max_width <= 0:
        return ""
    if font.measure(text) <= max_width:
        return text
    ellipsis = "…"
    if font.measure(ellipsis) > max_width:
        return ellipsis

    if mode == "tail":
        low, high, best = 0, len(text), ellipsis
        while low <= high:
            count = (low + high) // 2
            candidate = ellipsis + (text[-count:] if count else "")
            if font.measure(candidate) <= max_width:
                best, low = candidate, count + 1
            else:
                high = count - 1
        return best

    low, high, best = 0, len(text), ellipsis
    while low <= high:
        count = (low + high) // 2
        head_count = count // 3
        tail_count = count - head_count
        candidate = (
            text[:head_count] + ellipsis + (text[-tail_count:] if tail_count else "")
        )
        if font.measure(candidate) <= max_width:
            best, low = candidate, count + 1
        else:
            high = count - 1
    return best


def _short_name(name: str, limit: int = 26) -> str:
    if len(name) <= limit:
        return name
    keep = limit - 1
    head = keep // 3
    tail = keep - head
    return name[:head] + "…" + name[-tail:]


def _format_elapsed(seconds: float) -> str:
    if seconds < 1:
        return f"{max(1, round(seconds * 1000))} ms"
    return f"{seconds:.2f} 秒"


class MessageDialog(ctk.CTkToplevel):
    """与主界面风格一致的模态中文提示框。"""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        message: str,
        kind: str = "info",
        ui_family: str = "Microsoft YaHei UI",
    ) -> None:
        super().__init__(parent)
        self.withdraw()
        self._closed = False
        self._parent = parent
        self.title(title)
        self.configure(fg_color=C.BG)
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._close)

        palette = {
            "info": (C.ACCENT, C.ACCENT_SOFT, "i"),
            "success": (C.SUCCESS, C.SUCCESS_BG, "✓"),
            "warning": (C.WARN, C.WARN_BG, "!"),
            "error": (C.ERROR, C.ERROR_BG, "!"),
        }
        accent, soft, glyph = palette.get(kind, palette["info"])

        body = ctk.CTkFrame(self, fg_color=C.BG, corner_radius=0)
        body.pack(fill="both", expand=True, padx=24, pady=22)

        top = ctk.CTkFrame(body, fg_color="transparent")
        top.pack(fill="x")

        icon = ctk.CTkFrame(top, width=38, height=38, corner_radius=19, fg_color=soft)
        icon.pack(side="left", anchor="n")
        icon.pack_propagate(False)
        ctk.CTkLabel(
            icon,
            text=glyph,
            font=ctk.CTkFont(family=ui_family, size=18, weight="bold"),
            text_color=accent,
        ).place(relx=0.5, rely=0.5, anchor="center")

        text_frame = ctk.CTkFrame(top, fg_color="transparent")
        text_frame.pack(side="left", fill="x", expand=True, padx=(14, 0))
        ctk.CTkLabel(
            text_frame,
            text=title,
            font=ctk.CTkFont(family=ui_family, size=17, weight="bold"),
            text_color=C.TEXT,
            anchor="w",
            justify="left",
        ).pack(anchor="w")
        ctk.CTkLabel(
            text_frame,
            text=message,
            font=ctk.CTkFont(family=ui_family, size=13),
            text_color=C.BODY,
            anchor="w",
            justify="left",
            wraplength=420,
        ).pack(anchor="w", pady=(6, 0))

        footer = ctk.CTkFrame(body, fg_color="transparent")
        footer.pack(fill="x", pady=(18, 0))
        self._confirm_button = ctk.CTkButton(
            footer,
            text="知道了",
            width=104,
            height=36,
            corner_radius=10,
            border_width=0,
            fg_color=C.ACCENT,
            hover_color=C.ACCENT_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=ui_family, size=13, weight="bold"),
            command=self._close,
        )
        self._confirm_button.pack(side="right")

        self.bind("<Escape>", lambda _event: self._close())
        self.bind("<Return>", lambda _event: self._close())
        self._present()

    def _present(self) -> None:
        self.update_idletasks()
        width = max(420, self.winfo_reqwidth())
        height = max(168, self.winfo_reqheight())
        try:
            self._parent.update_idletasks()
            px = self._parent.winfo_rootx()
            py = self._parent.winfo_rooty()
            pw = self._parent.winfo_width()
            ph = self._parent.winfo_height()
        except tk.TclError:
            px = py = 0
            pw, ph = self.winfo_screenwidth(), self.winfo_screenheight()
        x = px + max(0, (pw - width) // 2)
        y = py + max(0, (ph - height) // 2)
        x = min(max(0, x), max(0, self.winfo_screenwidth() - width))
        y = min(max(0, y), max(0, self.winfo_screenheight() - height))
        # 直接调用 Tk 的实现，避免已经按像素计算好的尺寸被再次缩放。
        tk.Toplevel.geometry(self, f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.update_idletasks()
        self.lift()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self._confirm_button.focus_set()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class EncodeHashToolApp(ctk.CTk):
    """主窗口。"""

    def __init__(self) -> None:
        _enable_windows_dpi_awareness()
        ctk.set_appearance_mode("light")
        super().__init__()
        self.title(APP_TITLE)
        self.configure(fg_color=C.BG)
        self.minsize(MIN_WIDTH, MIN_HEIGHT)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._busy = False
        self._result_state = "idle"  # idle / working / success / error
        self.result_text = ""
        self.selected_file: Optional[FileInfo] = None
        self._result_width = 600
        self._file_info_width = 260
        self._worker_queue: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self._copy_feedback_job: Optional[str] = None
        self._meta_text = "从左侧输入文本或选择文件，开始一次处理。"
        self._input_modified_guard = False

        self._setup_fonts()
        self._build_header()
        self._build_content()
        self._center_window()
        self._update_input_count()
        self._refresh_controls()
        self.after(180, self._focus_input)

    # ------------------------------------------------------------------ fonts
    def _setup_fonts(self) -> None:
        families = set(tkfont.families(self))

        def pick(*names: str) -> str:
            for name in names:
                if name in families:
                    return name
            return "TkDefaultFont"

        ui = pick("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI")
        symbol = pick("Segoe UI Symbol", ui)
        mono = pick("Cascadia Mono", "Consolas", "Courier New")
        self._ui_family = ui
        self._symbol_family = symbol
        self._mono_family = mono

        self.f_title = ctk.CTkFont(family=ui, size=26, weight="bold")
        self.f_header_sub = ctk.CTkFont(family=ui, size=13)
        self.f_brand = ctk.CTkFont(family=symbol, size=20, weight="bold")
        self.f_card_title = ctk.CTkFont(family=ui, size=18, weight="bold")
        self.f_hint = ctk.CTkFont(family=ui, size=12)
        self.f_control = ctk.CTkFont(family=ui, size=13)
        self.f_input = ctk.CTkFont(family=ui, size=14)
        self.f_action = ctk.CTkFont(family=ui, size=14, weight="bold")
        self.f_secondary = ctk.CTkFont(family=ui, size=13)
        self.f_badge = ctk.CTkFont(family=ui, size=11, weight="bold")
        self.f_small = ctk.CTkFont(family=ui, size=12)
        self.f_meta = ctk.CTkFont(family=ui, size=12)
        self.f_file_name = ctk.CTkFont(family=ui, size=13, weight="bold")
        self.f_file_placeholder = ctk.CTkFont(family=ui, size=13)
        self.f_mono = ctk.CTkFont(family=mono, size=13)
        self.f_status = ctk.CTkFont(family=ui, size=11, weight="bold")
        self.f_empty_title = ctk.CTkFont(family=ui, size=15, weight="bold")
        self.f_empty_sub = ctk.CTkFont(family=ui, size=12)
        self.f_btn = ctk.CTkFont(family=ui, size=13, weight="bold")

    def _center_window(self) -> None:
        self.update_idletasks()
        scale = float(ctk.ScalingTracker.get_window_dpi_scaling(self)) or 1.0

        work_left, work_top = 0, 0
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        work_w, work_h = screen_w, screen_h
        if sys.platform == "win32":
            try:
                from ctypes import wintypes

                rect = wintypes.RECT()
                # SPI_GETWORKAREA：物理像素，已排除任务栏。
                if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(rect), 0
                ):
                    work_left, work_top = rect.left, rect.top
                    work_w, work_h = rect.right - rect.left, rect.bottom - rect.top
                    screen_w, screen_h = work_w, work_h
            except Exception:
                pass

        margin_x, margin_y = 24, 20
        available_w = max(640, work_w / scale - 2 * margin_x)
        available_h = max(480, work_h / scale - 2 * margin_y)
        width = int(min(WINDOW_WIDTH, available_w))
        height = int(min(WINDOW_HEIGHT, available_h))
        self.minsize(min(MIN_WIDTH, width), min(MIN_HEIGHT, height))
        x = int(work_left + max(0, (work_w - width * scale) / 2))
        y = int(work_top + max(0, (work_h - height * scale) / 2))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _focus_input(self) -> None:
        try:
            if self.winfo_exists():
                self.text_input.focus_set()
        except tk.TclError:
            pass

    # ----------------------------------------------------------------- header
    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(side="top", fill="x", padx=30, pady=(14, 10))

        brand = ctk.CTkFrame(
            header, width=42, height=42, corner_radius=13, fg_color=C.ACCENT
        )
        brand.pack(side="left")
        brand.pack_propagate(False)
        ctk.CTkLabel(
            brand,
            text="⇄",
            font=self.f_brand,
            text_color="#FFFFFF",
            width=42,
            height=42,
        ).place(relx=0.5, rely=0.5, anchor="center")

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", padx=(14, 0))
        ctk.CTkLabel(
            titles,
            text=APP_TITLE,
            font=self.f_title,
            text_color=C.TEXT,
            height=30,
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="文本与本地文件 · UTF-8 · RFC 4648",
            font=self.f_header_sub,
            text_color=C.MUTED,
            height=17,
        ).pack(anchor="w", pady=(1, 0))

        badge = ctk.CTkFrame(
            header,
            fg_color=C.CARD,
            corner_radius=17,
            border_width=1,
            border_color=C.CARD_BORDER,
        )
        badge.pack(side="right", pady=5)
        dot = ctk.CTkFrame(badge, width=8, height=8, corner_radius=4, fg_color=C.ACCENT)
        dot.pack(side="left", padx=(14, 8), pady=10)
        ctk.CTkLabel(
            badge,
            text="本地离线 · 数据不上传",
            font=self.f_small,
            text_color=C.MUTED,
            height=20,
        ).pack(side="left", padx=(0, 14), pady=5)

    # ---------------------------------------------------------------- content
    def _build_content(self) -> None:
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(side="top", fill="both", expand=True, padx=30, pady=(0, 16))
        content.grid_columnconfigure(0, weight=5, uniform="main")
        content.grid_columnconfigure(1, weight=6, uniform="main")
        content.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(content, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)

        self._build_text_card(left)
        self._build_file_card(left)
        self._build_result_card(content)

    def _build_text_card(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=C.CARD,
            corner_radius=18,
            border_width=1,
            border_color=C.CARD_BORDER,
        )
        card.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        self.text_card = card
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(4, weight=1)

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 0))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text="文本处理",
            font=self.f_card_title,
            text_color=C.TEXT,
            height=26,
        ).grid(row=0, column=0, sticky="w")
        badge = ctk.CTkFrame(
            header, width=56, height=21, corner_radius=9, fg_color=C.ACCENT_SOFT
        )
        badge.grid(row=0, column=1, sticky="e")
        badge.grid_propagate(False)
        ctk.CTkLabel(
            badge,
            text="UTF-8",
            font=self.f_badge,
            text_color=C.ACCENT,
            height=21,
        ).place(relx=0.5, rely=0.5, anchor="center")

        self.text_hint_label = ctk.CTkLabel(
            card,
            text=TEXT_OPERATIONS["Base64 编码"]["hint"],
            font=self.f_hint,
            text_color=C.MUTED,
            anchor="w",
            justify="left",
            height=18,
        )
        self.text_hint_label.grid(row=1, column=0, sticky="w", padx=22, pady=(2, 0))

        controls = ctk.CTkFrame(card, fg_color="transparent")
        controls.grid(row=2, column=0, sticky="ew", padx=22, pady=(10, 0))
        controls.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            controls,
            text="处理方式",
            font=self.f_small,
            text_color=C.MUTED,
            height=20,
        ).grid(row=0, column=0, sticky="w")
        self.operation_menu = ctk.CTkOptionMenu(
            controls,
            values=list(TEXT_OPERATIONS.keys()),
            width=198,
            height=36,
            corner_radius=10,
            fg_color=C.FIELD,
            button_color=C.ACCENT_SOFT,
            button_hover_color=C.ACCENT_SOFT_HOVER,
            text_color=C.TEXT,
            dropdown_fg_color=C.CARD,
            dropdown_hover_color=C.ACCENT_SOFT,
            dropdown_text_color=C.TEXT,
            font=self.f_control,
            dropdown_font=self.f_control,
            anchor="w",
            dynamic_resizing=False,
            command=self._on_operation_changed,
        )
        self.operation_menu.set("Base64 编码")
        self.operation_menu.grid(row=0, column=1, sticky="e")

        input_header = ctk.CTkFrame(card, fg_color="transparent")
        input_header.grid(row=3, column=0, sticky="ew", padx=22, pady=(9, 0))
        input_header.grid_columnconfigure(0, weight=1)
        self.input_label = ctk.CTkLabel(
            input_header,
            text="输入文本",
            font=self.f_btn,
            text_color=C.TEXT,
            height=20,
        )
        self.input_label.grid(row=0, column=0, sticky="w")
        self.input_count_label = ctk.CTkLabel(
            input_header,
            text="",
            font=self.f_small,
            text_color=C.FAINT,
            height=20,
        )
        self.input_count_label.grid(row=0, column=1, sticky="e")

        self.text_input = ctk.CTkTextbox(
            card,
            height=100,
            corner_radius=12,
            border_width=1,
            border_color=C.FIELD_BORDER,
            fg_color=C.FIELD,
            text_color=C.TEXT,
            font=self.f_input,
            wrap="char",
            activate_scrollbars=True,
            scrollbar_button_color=C.SCROLLBAR,
            scrollbar_button_hover_color=C.SCROLLBAR_HOVER,
        )
        self.text_input.grid(row=4, column=0, sticky="nsew", padx=22, pady=(6, 0))
        inner_input = self.text_input._textbox
        inner_input.configure(
            padx=6,
            pady=4,
            insertbackground=C.ACCENT,
            insertwidth=2,
            selectbackground=C.SELECT_BG,
            selectforeground=C.TEXT,
        )
        self.text_input.bind("<<Modified>>", self._on_input_modified)
        self.text_input.bind(
            "<FocusIn>", lambda _event: self.text_input.configure(border_color=C.ACCENT)
        )
        self.text_input.bind(
            "<FocusOut>",
            lambda _event: self.text_input.configure(border_color=C.FIELD_BORDER),
        )
        self.text_input.bind("<Control-Return>", self._run_text_operation)

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.grid(row=5, column=0, sticky="ew", padx=22, pady=(10, 16))
        actions.grid_columnconfigure(2, weight=1)
        self.run_button = ctk.CTkButton(
            actions,
            text="开始编码",
            width=122,
            height=38,
            corner_radius=11,
            border_width=0,
            fg_color=C.ACCENT,
            hover_color=C.ACCENT_HOVER,
            text_color="#FFFFFF",
            text_color_disabled="#EEF5F2",
            font=self.f_action,
            command=self._run_text_operation,
        )
        self.run_button.grid(row=0, column=0, sticky="w")
        self.clear_input_button = ctk.CTkButton(
            actions,
            text="清空输入",
            width=92,
            height=38,
            corner_radius=11,
            border_width=0,
            fg_color=C.BUTTON_SOFT,
            hover_color=C.BUTTON_SOFT_HOVER,
            text_color=C.BODY,
            font=self.f_secondary,
            command=self._clear_input,
        )
        self.clear_input_button.grid(row=0, column=1, sticky="w", padx=(9, 0))
        ctk.CTkLabel(
            actions,
            text="Ctrl + Enter",
            font=self.f_hint,
            text_color=C.FAINT,
            height=20,
        ).grid(row=0, column=2, sticky="e")

    def _build_file_card(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=C.CARD,
            corner_radius=18,
            border_width=1,
            border_color=C.CARD_BORDER,
        )
        card.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self.file_card = card
        card.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 0))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text="文件处理",
            font=self.f_card_title,
            text_color=C.TEXT,
            height=26,
        ).grid(row=0, column=0, sticky="w")
        badge = ctk.CTkFrame(
            header, width=102, height=21, corner_radius=9, fg_color=C.ACCENT_SOFT
        )
        badge.grid(row=0, column=1, sticky="e")
        badge.grid_propagate(False)
        ctk.CTkLabel(
            badge,
            text="Base64 ≤ 5 MB",
            font=self.f_badge,
            text_color=C.ACCENT,
            height=21,
        ).place(relx=0.5, rely=0.5, anchor="center")

        ctk.CTkLabel(
            card,
            text="分段读取；MD5 / SHA256 不限大小。",
            font=self.f_hint,
            text_color=C.MUTED,
            anchor="w",
            justify="left",
            height=18,
        ).grid(row=1, column=0, sticky="w", padx=22, pady=(2, 0))

        picker = ctk.CTkFrame(
            card,
            fg_color=C.FIELD,
            corner_radius=12,
            border_width=1,
            border_color=C.FIELD_BORDER,
        )
        picker.grid(row=2, column=0, sticky="ew", padx=22, pady=(10, 0))
        picker.grid_columnconfigure(1, weight=1)
        self.choose_file_button = ctk.CTkButton(
            picker,
            text="选择文件",
            width=92,
            height=34,
            corner_radius=9,
            border_width=0,
            fg_color=C.ACCENT_SOFT,
            hover_color=C.ACCENT_SOFT_HOVER,
            text_color=C.ACCENT,
            text_color_disabled=C.DISABLED_TEXT,
            font=self.f_btn,
            command=self._choose_file,
        )
        self.choose_file_button.grid(row=0, column=0, padx=(12, 10), pady=9)

        self._file_info_frame = ctk.CTkFrame(picker, fg_color="transparent")
        self._file_info_frame.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=8)
        self._file_info_frame.grid_columnconfigure(0, weight=1)
        self.file_name_label = ctk.CTkLabel(
            self._file_info_frame,
            text="尚未选择文件",
            font=self.f_file_placeholder,
            text_color=C.MUTED,
            anchor="w",
            justify="left",
            height=20,
        )
        self.file_name_label.grid(row=0, column=0, sticky="w")
        self.file_path_label = ctk.CTkLabel(
            self._file_info_frame,
            text="支持任意类型文件，哈希不限大小",
            font=self.f_small,
            text_color=C.FAINT,
            anchor="w",
            justify="left",
            height=16,
        )
        self.file_path_label.grid(row=1, column=0, sticky="w", pady=(1, 0))
        self._file_info_frame.bind("<Configure>", self._on_file_info_resize)

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", padx=22, pady=(10, 0))
        for index in range(3):
            actions.grid_columnconfigure(index, weight=1, uniform="file_action")
        self.file_action_buttons: dict[str, ctk.CTkButton] = {}
        labels = {"md5": "MD5", "sha256": "SHA256", "base64": "转 Base64"}
        for index, (key, label) in enumerate(labels.items()):
            button = ctk.CTkButton(
                actions,
                text=label,
                width=80,
                height=36,
                corner_radius=10,
                border_width=0,
                fg_color=C.BUTTON_SOFT,
                hover_color=C.BUTTON_SOFT_HOVER,
                text_color=C.TEXT,
                text_color_disabled=C.DISABLED_TEXT,
                font=self.f_btn,
                command=lambda op_key=key: self._run_file_operation(op_key),
            )
            button.grid(
                row=0,
                column=index,
                sticky="ew",
                padx=(0 if index == 0 else 4, 0 if index == 2 else 4),
            )
            self.file_action_buttons[key] = button

        self.file_progress_bar = ctk.CTkProgressBar(
            card,
            height=6,
            corner_radius=3,
            border_width=0,
            fg_color=C.TRACK,
            progress_color=C.TRACK,
        )
        self.file_progress_bar.grid(row=4, column=0, sticky="ew", padx=22, pady=(10, 5))
        self.file_progress_bar.set(0)

        self.file_status_label = ctk.CTkLabel(
            card,
            text="请选择文件后开始处理",
            font=self.f_small,
            text_color=C.MUTED,
            anchor="w",
            justify="left",
            height=16,
        )
        self.file_status_label.grid(row=5, column=0, sticky="w", padx=22, pady=(0, 16))

    def _build_result_card(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=C.CARD,
            corner_radius=18,
            border_width=1,
            border_color=C.CARD_BORDER,
        )
        card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(2, weight=1)
        self._result_card = card

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=24, pady=(18, 0))
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            top,
            text="处理结果",
            font=self.f_card_title,
            text_color=C.TEXT,
            height=26,
        ).grid(row=0, column=0, sticky="w")
        self.status_pill = ctk.CTkFrame(top, fg_color=C.BUTTON_SOFT, corner_radius=10)
        self.status_pill.grid(row=0, column=1, sticky="e")
        self.status_label = ctk.CTkLabel(
            self.status_pill,
            text="等待处理",
            font=self.f_status,
            text_color=C.MUTED,
            height=22,
        )
        self.status_label.pack(padx=11, pady=2)

        self.meta_label = ctk.CTkLabel(
            card,
            text=self._meta_text,
            font=self.f_small,
            text_color=C.MUTED,
            anchor="w",
            justify="left",
            height=18,
        )
        self.meta_label.grid(row=1, column=0, sticky="ew", padx=24, pady=(4, 0))

        self._result_stack = ctk.CTkFrame(card, fg_color="transparent")
        self._result_stack.grid(row=2, column=0, sticky="nsew", padx=24, pady=(11, 0))
        self._result_stack.grid_columnconfigure(0, weight=1)
        self._result_stack.grid_rowconfigure(0, weight=1)

        self.empty_state = ctk.CTkFrame(self._result_stack, fg_color="transparent")
        self.empty_state.grid(row=0, column=0, sticky="nsew")
        empty_center = ctk.CTkFrame(self.empty_state, fg_color="transparent")
        empty_center.place(relx=0.5, rely=0.46, anchor="center")
        tile = ctk.CTkLabel(
            empty_center,
            text="⇄",
            font=ctk.CTkFont(family=self._symbol_family, size=25, weight="bold"),
            text_color=C.ACCENT,
            fg_color=C.ACCENT_SOFT,
            bg_color=C.CARD,
            width=68,
            height=68,
            corner_radius=22,
        )
        tile.pack()
        ctk.CTkLabel(
            empty_center,
            text="结果将在这里显示",
            font=self.f_empty_title,
            text_color=C.TEXT,
            height=24,
        ).pack(pady=(16, 0))
        ctk.CTkLabel(
            empty_center,
            text="在左侧输入文本或选择文件，\n然后开始一次编码、解码或哈希计算。",
            font=self.f_empty_sub,
            text_color=C.MUTED,
            justify="center",
            height=40,
        ).pack(pady=(5, 0))

        self.result_box = ctk.CTkTextbox(
            self._result_stack,
            corner_radius=14,
            border_width=1,
            border_color=C.FIELD_BORDER,
            fg_color=C.FIELD,
            text_color=C.TEXT,
            font=self.f_mono,
            wrap="char",
            activate_scrollbars=True,
            scrollbar_button_color=C.SCROLLBAR,
            scrollbar_button_hover_color=C.SCROLLBAR_HOVER,
        )
        self.result_box.grid(row=0, column=0, sticky="nsew")
        inner_result = self.result_box._textbox
        inner_result.configure(
            padx=8,
            pady=6,
            selectbackground=C.SELECT_BG,
            selectforeground=C.TEXT,
        )
        self.result_box.grid_remove()
        self.result_box.configure(state="disabled")

        footer = ctk.CTkFrame(card, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=24, pady=(11, 16))
        footer.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            footer,
            text="本地计算 · 结果不上传",
            font=self.f_small,
            text_color=C.FAINT,
            height=20,
        ).grid(row=0, column=0, sticky="w")
        self.clear_result_button = ctk.CTkButton(
            footer,
            text="清空结果",
            width=92,
            height=38,
            corner_radius=11,
            border_width=0,
            fg_color=C.BUTTON_SOFT,
            hover_color=C.BUTTON_SOFT_HOVER,
            text_color=C.BODY,
            text_color_disabled=C.DISABLED_TEXT,
            font=self.f_secondary,
            command=self._clear_result,
        )
        self.clear_result_button.grid(row=0, column=1, padx=(0, 8))
        self.copy_button = ctk.CTkButton(
            footer,
            text="复制结果",
            width=126,
            height=38,
            corner_radius=11,
            border_width=0,
            fg_color=C.ACCENT,
            hover_color=C.ACCENT_HOVER,
            text_color="#FFFFFF",
            text_color_disabled="#EEF5F2",
            font=self.f_btn,
            command=self._copy_result,
        )
        self.copy_button.grid(row=0, column=2)
        card.bind("<Configure>", self._on_result_card_resize)

    # --------------------------------------------------------------- resizing
    def _on_file_info_resize(self, event: Any) -> None:
        width = max(60, int(event.width) - 2)
        if width == self._file_info_width:
            return
        self._file_info_width = width
        self._render_file_info()

    def _on_result_card_resize(self, event: Any) -> None:
        width = int(event.width)
        if width <= 0 or width == self._result_width:
            return
        self._result_width = width
        self._render_meta()

    def _render_meta(self) -> None:
        available = max(80, self._result_width - 48)
        scale = float(ctk.ScalingTracker.get_widget_scaling(self)) or 1.0
        shown = _elide(self._meta_text, self.f_meta, available / scale, mode="tail")
        if self.meta_label.cget("text") != shown:
            self.meta_label.configure(text=shown)

    def _set_meta(self, text: str) -> None:
        self._meta_text = text
        self._render_meta()

    def _render_file_info(self) -> None:
        width = max(60, self._file_info_width)
        scale = float(ctk.ScalingTracker.get_widget_scaling(self)) or 1.0
        font_width = width / scale
        if self.selected_file is None:
            name_text = "尚未选择文件"
            detail_text = "支持任意类型文件，哈希不限大小"
            name_font, name_color = self.f_file_placeholder, C.MUTED
            detail_font, detail_color = self.f_small, C.FAINT
        else:
            info = self.selected_file
            name_text = _elide(info.name, self.f_file_name, font_width, mode="middle")
            detail_text = _elide(info.path, self.f_small, font_width, mode="tail")
            name_font, name_color = self.f_file_name, C.TEXT
            detail_font, detail_color = self.f_small, C.MUTED

        if self.file_name_label.cget("text") != name_text:
            self.file_name_label.configure(
                text=name_text, font=name_font, text_color=name_color
            )
        else:
            self.file_name_label.configure(font=name_font, text_color=name_color)
        if self.file_path_label.cget("text") != detail_text:
            self.file_path_label.configure(
                text=detail_text, font=detail_font, text_color=detail_color
            )
        else:
            self.file_path_label.configure(font=detail_font, text_color=detail_color)

    # ------------------------------------------------------------ text events
    def _on_operation_changed(self, value: str) -> None:
        operation = TEXT_OPERATIONS.get(value, TEXT_OPERATIONS["Base64 编码"])
        self.text_hint_label.configure(text=operation["hint"])
        if operation["key"] == "b64_decode":
            input_label = "输入 Base64 文本"
        elif operation["key"] == "b64url_decode":
            input_label = "输入 Base64URL 文本"
        else:
            input_label = "输入文本"
        self.input_label.configure(text=input_label)
        self.run_button.configure(text=operation["action"])

    def _on_input_modified(self, _event: Any = None) -> None:
        if self._input_modified_guard:
            return
        self._input_modified_guard = True
        try:
            self.text_input._textbox.edit_modified(False)
        except tk.TclError:
            pass
        finally:
            self._input_modified_guard = False
        self._update_input_count()

    def _update_input_count(self) -> None:
        try:
            text = self.text_input.get("1.0", "end-1c")
        except tk.TclError:
            return
        utf8_size = len(text.encode("utf-8", "replace"))
        self.input_count_label.configure(text=f"{len(text):,} 字符 · {utf8_size:,} B")

    def _clear_input(self) -> None:
        self.text_input.delete("1.0", "end")
        self._update_input_count()
        self.text_input.focus_set()

    def _run_text_operation(self, _event: Any = None) -> str:
        if self._busy:
            return "break"
        label = self.operation_menu.get()
        operation = TEXT_OPERATIONS.get(label, TEXT_OPERATIONS["Base64 编码"])
        key = operation["key"]
        text = self.text_input.get("1.0", "end-1c")

        if key.endswith("_decode"):
            if not text.strip():
                kind = "Base64URL" if key == "b64url_decode" else "Base64"
                self.show_dialog("提示", f"请输入需要解码的 {kind} 字符串。", "info")
                return "break"
        elif text == "":
            self.show_dialog("提示", "请输入需要处理的文本。", "info")
            return "break"

        try:
            if key == "b64_encode":
                result = encode_base64_text(text)
                meta = self._text_meta(label, text, result)
            elif key == "b64_decode":
                result = decode_base64_text(text)
                meta = self._text_meta(label, text, result)
            elif key == "b64url_encode":
                result = encode_base64url_text(text)
                meta = self._text_meta(label, text, result)
            elif key == "b64url_decode":
                result = decode_base64url_text(text)
                meta = self._text_meta(label, text, result)
            elif key == "md5":
                result = hash_text(text, "md5")
                meta = (
                    f"MD5 指纹 · 输入 {len(text.encode('utf-8')):,} B · "
                    "32 位小写十六进制"
                )
            else:
                result = hash_text(text, "sha256")
                meta = (
                    f"SHA256 指纹 · 输入 {len(text.encode('utf-8')):,} B · "
                    "64 位小写十六进制"
                )
        except EncodeHashError as exc:
            title = self._dialog_title_for(exc)
            detail = str(exc)
            if isinstance(exc, Base64FormatError):
                guidance = self._decoding_guidance(key)
                if guidance:
                    detail = f"{detail}\n\n{guidance}"
            self._show_failure(title, detail, f"{label} · 失败")
            self._refresh_controls()
            self.show_dialog(title, detail, "error")
            return "break"
        except Exception as exc:  # 防止未预期异常让窗口无提示地失效
            title = "处理失败"
            detail = f"发生未预期的错误（{type(exc).__name__}）。请重试。"
            self._show_failure(title, detail, f"{label} · 失败")
            self._refresh_controls()
            self.show_dialog(title, detail, "error")
            return "break"

        self._show_success(result, meta)
        self._refresh_controls()
        return "break"

    def _text_meta(self, label: str, source: str, result: str) -> str:
        if "编码" in label:
            return (
                f"{label} · {len(source):,} 字符 / "
                f"{len(source.encode('utf-8')):,} B → {len(result):,} 字符"
            )
        return (
            f"{label} · {len(source):,} 字符 → {len(result):,} 字符 / "
            f"{len(result.encode('utf-8')):,} B"
        )

    def _decoding_guidance(self, key: str) -> str:
        if key == "b64_decode":
            return (
                "提示：当前处理方式是「Base64 解码」，输入内容应为 Base64 字符串。"
                "如果要编码普通文本，请把“处理方式”切换为「Base64 编码」。"
            )
        if key == "b64url_decode":
            return (
                "提示：当前处理方式是「Base64URL 解码」，"
                "输入内容应为 Base64URL 字符串。"
                "如果要编码普通文本，请把“处理方式”切换为「Base64URL 编码」。"
            )
        return ""

    # ------------------------------------------------------------ file events
    def _choose_file(self) -> None:
        if self._busy:
            return
        path = filedialog.askopenfilename(
            parent=self,
            title="选择本地文件",
            filetypes=[("所有文件", "*.*")],
        )
        if not path:
            return
        self.select_file(path)

    def select_file(self, path: Any) -> bool:
        """校验并选中文件；无法访问时弹窗并保持原选择。

        文件大小不在这里拦截：MD5 / SHA256 不限大小，是否超过 Base64
        的 5 MB 上限由点击“转 Base64”时单独判断。
        """

        try:
            info = inspect_file(path)
        except FileReadError as exc:
            self.show_dialog("文件读取失败", str(exc), "error")
            return False
        except Exception as exc:
            detail = f"发生未预期的错误（{type(exc).__name__}），无法读取该文件。"
            self.show_dialog("文件读取失败", detail, "error")
            return False

        self.selected_file = info
        self._file_info_width = max(60, self._file_info_frame.winfo_width() - 2)
        self._render_file_info()
        self.file_progress_bar.configure(progress_color=C.TRACK)
        self.file_progress_bar.set(0)
        base64_state = (
            "Base64 超限" if info.size > MAX_BASE64_FILE_BYTES else "可转 Base64"
        )
        self.file_status_label.configure(
            text=f"已选文件 · {format_file_size(info.size)} · {base64_state}"
        )
        self._refresh_controls()
        return True

    def _run_file_operation(self, key: str) -> None:
        if self._busy:
            return
        if key not in FILE_OPERATIONS:
            return
        info = self.selected_file
        if info is None:
            self.show_dialog("提示", "请先选择要处理的文件。", "info")
            return
        if key == "base64" and info.size > MAX_BASE64_FILE_BYTES:
            self.show_dialog(
                "文件超出 Base64 限制",
                "文件转 Base64 仅支持不超过 5 MB"
                f"（{MAX_BASE64_FILE_BYTES:,} 字节）的文件；"
                f"当前文件为 {info.size:,} 字节（{format_file_size(info.size)}），"
                "已拒绝转换。\n\nMD5 和 SHA256 不受此限制，仍可正常计算。",
                "error",
            )
            return

        self._reset_copy_feedback()
        self._busy = True
        self.file_progress_bar.configure(progress_color=C.ACCENT)
        self.file_progress_bar.set(0)
        self.file_status_label.configure(text="正在分段读取并处理… 0%")
        self._show_working(
            f"{FILE_OPERATIONS[key]} · {_short_name(info.name)} · "
            f"{format_file_size(info.size)}"
        )
        self._refresh_controls()

        worker = threading.Thread(
            target=self._file_worker,
            args=(key, info),
            daemon=True,
            name=f"encodehash-{key}",
        )
        worker.start()
        self.after(20, self._poll_worker)

    def _file_worker(self, key: str, info: FileInfo) -> None:
        started = time.perf_counter()
        last_emit = [0.0]

        def on_progress(done: int, total: int) -> None:
            now = time.perf_counter()
            if now - last_emit[0] >= 0.025 or done >= total:
                last_emit[0] = now
                try:
                    self._worker_queue.put_nowait(("progress", done, total))
                except queue.Full:
                    pass

        try:
            if key == "md5":
                result = hash_file(info.path, "md5", on_progress)
            elif key == "sha256":
                result = hash_file(info.path, "sha256", on_progress)
            else:
                result = encode_file_base64(info.path, on_progress)
            elapsed = time.perf_counter() - started
            self._worker_queue.put(("done", key, info, result, elapsed))
        except EncodeHashError as exc:
            elapsed = time.perf_counter() - started
            self._worker_queue.put(
                ("failed", key, info, self._dialog_title_for(exc), str(exc), elapsed)
            )
        except Exception as exc:
            elapsed = time.perf_counter() - started
            self._worker_queue.put(
                (
                    "failed",
                    key,
                    info,
                    "处理失败",
                    f"发生未预期的错误（{type(exc).__name__}）。请重试。",
                    elapsed,
                )
            )

    def _poll_worker(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        finished = False
        while True:
            try:
                message = self._worker_queue.get_nowait()
            except queue.Empty:
                break
            kind = message[0]
            if kind == "progress":
                _, done, total = message
                if not self._busy:
                    continue
                fraction = 0.0 if total <= 0 else min(1.0, done / total)
                self.file_progress_bar.set(fraction)
                percent = min(100, round(fraction * 100))
                self.file_status_label.configure(text=f"正在分段读取并处理… {percent}%")
            elif kind == "done":
                _, key, info, result, elapsed = message
                finished = True
                self._finish_file_operation(key, info, result, elapsed)
            elif kind == "failed":
                _, key, info, title, detail, elapsed = message
                finished = True
                self._fail_file_operation(key, info, title, detail)

        if self._busy and not finished:
            self.after(20, self._poll_worker)

    def _finish_file_operation(
        self, key: str, info: FileInfo, result: str, elapsed: float
    ) -> None:
        self._busy = False
        self.file_progress_bar.set(1.0)
        self.file_status_label.configure(
            text=(
                f"处理完成 · {format_file_size(info.size)} · {_format_elapsed(elapsed)}"
            )
        )
        meta = (
            f"{FILE_OPERATIONS[key]} · {_short_name(info.name)} · "
            f"{format_file_size(info.size)} · 耗时 {_format_elapsed(elapsed)}"
        )
        empty_text = (
            "（空文件，Base64 结果为空字符串）" if key == "base64" else "（结果为空）"
        )
        self._show_success(result, meta, empty_text=empty_text)
        self._refresh_controls()

    def _fail_file_operation(
        self, key: str, info: FileInfo, title: str, detail: str
    ) -> None:
        self._busy = False
        self.file_progress_bar.configure(progress_color=C.TRACK)
        self.file_progress_bar.set(0)
        self.file_status_label.configure(text="处理失败，请查看提示")
        self._show_failure(
            title,
            detail,
            f"{FILE_OPERATIONS[key]} · {_short_name(info.name)} · 失败",
        )
        self._refresh_controls()
        self.show_dialog(title, detail, "error")

    # ---------------------------------------------------------- result display
    def _dialog_title_for(self, exc: BaseException) -> str:
        if isinstance(exc, Base64FormatError):
            return "格式错误"
        if isinstance(exc, TextDecodingError):
            return "解码失败"
        if isinstance(exc, TextEncodingError):
            return "编码失败"
        if isinstance(exc, FileTooLargeError):
            return "文件超出 Base64 限制"
        if isinstance(exc, FileReadError):
            return "文件读取失败"
        return "处理失败"

    def _set_status(self, state: str, text: str) -> None:
        colors = {
            "idle": (C.BUTTON_SOFT, C.MUTED),
            "busy": (C.WARN_BG, C.WARN),
            "success": (C.SUCCESS_BG, C.SUCCESS),
            "error": (C.ERROR_BG, C.ERROR),
        }
        background, foreground = colors.get(state, colors["idle"])
        self.status_pill.configure(fg_color=background)
        self.status_label.configure(text=text, text_color=foreground)

    def _write_result_box(self, text: str, color: str) -> None:
        box = self.result_box
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled", text_color=color)
        box.yview_moveto(0.0)
        self.empty_state.grid_remove()
        box.grid()

    def _show_success(
        self, result: str, meta: str, empty_text: str = "（结果为空）"
    ) -> None:
        self._reset_copy_feedback()
        self._result_state = "success"
        self.result_text = result
        self._set_meta(meta)
        if result:
            self._write_result_box(result, C.TEXT)
        else:
            self._write_result_box(empty_text, C.MUTED)
        self._set_status("success", "成功")

    def _show_failure(self, title: str, detail: str, meta: str) -> None:
        self._reset_copy_feedback()
        self._result_state = "error"
        self.result_text = ""
        self._set_meta(meta)
        self._write_result_box(f"{title}\n\n{detail}", C.ERROR)
        self._set_status("error", "失败")

    def _show_working(self, meta: str) -> None:
        self._reset_copy_feedback()
        self._result_state = "working"
        self.result_text = ""
        self._set_meta(meta)
        self._write_result_box("正在分段读取并处理文件，请稍候…", C.MUTED)
        self._set_status("busy", "处理中")

    def _clear_result(self) -> None:
        if self._busy:
            return
        self._reset_copy_feedback()
        self._result_state = "idle"
        self.result_text = ""
        self._set_meta("从左侧输入文本或选择文件，开始一次处理。")
        self.empty_state.grid()
        self.result_box.grid_remove()
        self._set_status("idle", "等待处理")
        self._refresh_controls()

    # -------------------------------------------------------------- clipboard
    def _copy_result(self) -> None:
        if self._busy or not self.result_text:
            return
        try:
            copy_text(self, self.result_text)
        except ClipboardError as exc:
            self.show_dialog("复制失败", str(exc), "error")
            return
        self._flash_copy_feedback()

    def _flash_copy_feedback(self) -> None:
        self._cancel_copy_feedback_job()
        self.copy_button.configure(
            text="已复制 ✓",
            fg_color=C.SUCCESS,
            hover_color=C.SUCCESS_HOVER,
        )
        self._copy_feedback_job = self.after(1600, self._end_copy_feedback)

    def _end_copy_feedback(self) -> None:
        self._copy_feedback_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        enabled = bool(self.result_text) and not self._busy
        self.copy_button.configure(
            text="复制结果",
            fg_color=C.ACCENT if enabled else C.ACCENT_DISABLED,
            hover_color=C.ACCENT_HOVER if enabled else C.ACCENT_DISABLED,
        )

    def _cancel_copy_feedback_job(self) -> None:
        if self._copy_feedback_job is not None:
            try:
                self.after_cancel(self._copy_feedback_job)
            except (tk.TclError, ValueError):
                pass
            self._copy_feedback_job = None

    def _reset_copy_feedback(self) -> None:
        self._cancel_copy_feedback_job()
        if hasattr(self, "copy_button"):
            self.copy_button.configure(text="复制结果")

    def _refresh_controls(self) -> None:
        busy = self._busy
        self.run_button.configure(
            state="disabled" if busy else "normal",
            fg_color=C.ACCENT_DISABLED if busy else C.ACCENT,
            hover_color=C.ACCENT_DISABLED if busy else C.ACCENT_HOVER,
            text=TEXT_OPERATIONS.get(
                self.operation_menu.get(), TEXT_OPERATIONS["Base64 编码"]
            )["action"],
        )
        self.operation_menu.configure(state="disabled" if busy else "normal")
        self.choose_file_button.configure(state="disabled" if busy else "normal")
        file_state = (
            "normal" if (self.selected_file is not None and not busy) else "disabled"
        )
        for button in self.file_action_buttons.values():
            button.configure(state=file_state)

        copy_enabled = bool(self.result_text) and not busy
        feedback_active = self._copy_feedback_job is not None and copy_enabled
        self.copy_button.configure(
            state="normal" if copy_enabled else "disabled",
            fg_color=(
                C.SUCCESS
                if feedback_active
                else (C.ACCENT if copy_enabled else C.ACCENT_DISABLED)
            ),
            hover_color=(
                C.SUCCESS_HOVER
                if feedback_active
                else (C.ACCENT_HOVER if copy_enabled else C.ACCENT_DISABLED)
            ),
        )
        clear_enabled = (not busy) and self._result_state in ("success", "error")
        self.clear_result_button.configure(
            state="normal" if clear_enabled else "disabled"
        )

    # ------------------------------------------------------------------ dialog
    def show_dialog(self, title: str, message: str, kind: str = "info") -> None:
        dialog = MessageDialog(self, title, message, kind, ui_family=self._ui_family)
        self.wait_window(dialog)

    def _on_close(self) -> None:
        self._cancel_copy_feedback_job()
        try:
            # 只取消计时器本身，不删除 Tcl 命令；后者会与控件销毁时的清理冲突。
            for after_id in self.tk.call("after", "info"):
                try:
                    self.tk.call("after", "cancel", after_id)
                except tk.TclError:
                    pass
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


def main() -> None:
    app = EncodeHashToolApp()
    app.mainloop()


if __name__ == "__main__":
    main()
