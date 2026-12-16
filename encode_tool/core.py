"""编解码与哈希核心逻辑。

本模块只依赖 Python 标准库，不包含任何界面代码，便于单独测试与复用。
文本一律按 UTF-8 处理；Base64 / Base64URL 规则遵循 RFC 4648。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from typing import Callable, Optional, Union

MAX_BASE64_FILE_BYTES = 5 * 1024 * 1024  # 文件转 Base64 上限：5 MB = 5,242,880 字节
CHUNK_SIZE = 64 * 1024  # 分段读取：64 KB
SUPPORTED_HASHES = ("md5", "sha256")

PathLike = Union[str, os.PathLike]
ProgressCallback = Callable[[int, int], None]

_BASE64_INVALID = {
    "std": re.compile(r"[^A-Za-z0-9+/]"),
    "url": re.compile(r"[^A-Za-z0-9_-]"),
}
_BASE64_HINT = {
    "std": (
        "标准 Base64 仅支持 A-Z、a-z、0-9、+、/ 和末尾填充符“=”，"
        "中间不能包含空格或换行。"
    ),
    "url": (
        "Base64URL 仅支持 A-Z、a-z、0-9、-、_ 和末尾填充符“=”，中间不能包含空格或换行。"
    ),
}
_URL_TO_STD = str.maketrans("-_", "+/")
_READ_LIMIT_DETAIL = (
    "文件在读取过程中超过文件转 Base64 的 5 MB"
    f"（{MAX_BASE64_FILE_BYTES:,} 字节）上限，已终止转换。"
)


class EncodeHashError(Exception):
    """可直接展示给用户的错误基类（message 不包含弹窗标题）。"""


class Base64FormatError(EncodeHashError):
    """Base64 / Base64URL 字符串格式不合法。弹窗标题为「格式错误」。"""


class TextEncodingError(EncodeHashError):
    """文本无法编码为 UTF-8。"""


class TextDecodingError(EncodeHashError):
    """解码得到的字节不是合法 UTF-8 文本。"""


class FileTooLargeError(EncodeHashError):
    """文件转 Base64 时超过 5 MB 上限。MD5 / SHA256 不受此限制。"""


class FileReadError(EncodeHashError):
    """文件不存在、无权限、不是普通文件或读取失败。"""


@dataclass(frozen=True)
class FileInfo:
    """通过校验的本地文件信息。path 为绝对路径。"""

    path: str
    name: str
    size: int


def format_file_size(size: int) -> str:
    """把字节数格式化为便于阅读的字符串。"""

    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= 1024
        if value < 1024 or unit == "PB":
            return f"{value:.2f} {unit}"
    return f"{value:.2f} PB"  # pragma: no cover - 循环中必然返回


def _utf8_bytes(text: str) -> bytes:
    if not isinstance(text, str):
        raise TypeError("text must be str")
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise TextEncodingError("文本包含无法用 UTF-8 表示的字符。") from exc


def _illegal_char_fragment(char: str) -> str:
    names = {"\n": "换行符", "\r": "回车符", "\t": "制表符"}
    if char in names:
        return f"包含非法字符（{names[char]}）"
    if char.isspace():
        return "包含非法字符（空白字符）"
    return f"包含非法字符“{char}”"


def _normalize_base64(encoded: str, *, urlsafe: bool) -> str:
    """校验 Base64 字符串并补全为 4 的倍数。

    规则：
    - 忽略首尾空白，但拒绝字符串内部的空白；
    - 只允许当前模式对应的字母表与末尾填充符；
    - 允许省略或只写出一部分末尾填充符（例如 YQ / YQ= 都按 YQ== 解析）；
    - 拒绝非法字符、位置错误的填充、过量填充，以及长度除以 4 余 1 的输入。
    """

    if not isinstance(encoded, str):
        raise TypeError("encoded must be str")

    kind = "url" if urlsafe else "std"
    text = encoded.strip()
    if not text:
        return ""

    first_pad = text.find("=")
    if first_pad == -1:
        body, padding = text, ""
    else:
        body, padding = text[:first_pad], text[first_pad:]
        if any(char != "=" for char in padding):
            raise Base64FormatError("填充符“=”只能出现在字符串末尾。")

    match = _BASE64_INVALID[kind].search(body)
    if match:
        raise Base64FormatError(
            f"{_illegal_char_fragment(match.group(0))}。{_BASE64_HINT[kind]}"
        )

    remainder = len(body) % 4
    if remainder == 1:
        raise Base64FormatError(
            "有效字符数量不正确（长度除以 4 余 1），无法还原为完整字节。"
        )

    required_padding = (4 - remainder) % 4
    if len(padding) > required_padding:
        raise Base64FormatError("末尾填充符“=”的数量不正确。")

    return body + "=" * required_padding


def encode_base64(data: bytes, *, urlsafe: bool = False) -> str:
    """把字节编码为 Base64 文本。

    标准模式保留末尾“=”填充；URL 安全模式替换字符并移除全部末尾填充。
    """

    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("data must be bytes-like")
    raw = bytes(data)
    if urlsafe:
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return base64.b64encode(raw).decode("ascii")


def decode_base64_to_bytes(encoded: str, *, urlsafe: bool = False) -> bytes:
    """严格校验并解码 Base64 / Base64URL 文本为原始字节。"""

    padded = _normalize_base64(encoded, urlsafe=urlsafe)
    if not padded:
        return b""
    if urlsafe:
        padded = padded.translate(_URL_TO_STD)
    try:
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Base64FormatError("Base64 内容无法解码，请检查字符与填充。") from exc


def encode_base64_text(text: str) -> str:
    """按 UTF-8 编码文本，再输出带标准填充的 Base64。"""

    return encode_base64(_utf8_bytes(text))


def encode_base64url_text(text: str) -> str:
    """按 UTF-8 编码文本，再输出无填充的 Base64URL。"""

    return encode_base64(_utf8_bytes(text), urlsafe=True)


def _decode_to_text(encoded: str, *, urlsafe: bool) -> str:
    raw = decode_base64_to_bytes(encoded, urlsafe=urlsafe)
    label = "Base64URL" if urlsafe else "Base64"
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TextDecodingError(
            f"{label} 内容解码后不是有效的 UTF-8 文本，"
            "无法还原为文本（可能为二进制数据）。"
        ) from exc


def decode_base64_text(encoded: str) -> str:
    """解码标准 Base64 文本；自动兼容省略或缺少末尾填充的输入。"""

    return _decode_to_text(encoded, urlsafe=False)


def decode_base64url_text(encoded: str) -> str:
    """解码 Base64URL 文本；自动补全末尾填充并还原 UTF-8 文本。"""

    return _decode_to_text(encoded, urlsafe=True)


def _normalize_algorithm(algorithm: str) -> str:
    if not isinstance(algorithm, str):
        raise TypeError("algorithm must be str")
    normalized = algorithm.strip().lower().replace("-", "")
    if normalized not in SUPPORTED_HASHES:
        raise ValueError(f"不支持的哈希算法：{algorithm!r}")
    return normalized


def hash_text(text: str, algorithm: str) -> str:
    """按 UTF-8 字节计算文本的 MD5 / SHA256，返回小写十六进制。"""

    normalized = _normalize_algorithm(algorithm)
    return hashlib.new(normalized, _utf8_bytes(text)).hexdigest()


def _display_name(path: str) -> str:
    return os.path.basename(path) or path or "该文件"


def _too_large_detail(size: int) -> str:
    return (
        f"文件大小 {size:,} 字节（约 {format_file_size(size)}），"
        f"超过文件转 Base64 的 5 MB（{MAX_BASE64_FILE_BYTES:,} 字节）上限，"
        "已拒绝转换。"
    )


def _stat_error_detail(exc: OSError, name: str) -> str:
    if isinstance(exc, FileNotFoundError):
        return f"找不到文件“{name}”，它可能已被移动或删除。"
    if isinstance(exc, PermissionError):
        return f"没有权限读取文件“{name}”，或文件正被其他程序占用。"
    return f"无法访问文件“{name}”，文件可能已损坏、被占用或没有读取权限。"


def _read_error_detail(exc: OSError, name: str) -> str:
    if isinstance(exc, FileNotFoundError):
        return f"文件“{name}”在读取过程中消失，可能已被移动或删除。"
    if isinstance(exc, PermissionError):
        return f"没有权限读取文件“{name}”，或文件正被其他程序占用。"
    return f"读取文件“{name}”时出错，文件可能已损坏、被占用或无法访问。"


def inspect_file(path: PathLike) -> FileInfo:
    """校验文件存在且为普通文件，返回文件信息（不限制大小）。"""

    try:
        raw_path = os.fspath(path)
    except TypeError as exc:
        raise FileReadError("未提供有效的文件路径。") from exc
    path_str = os.fsdecode(raw_path)
    if not path_str:
        raise FileReadError("未提供有效的文件路径。")

    name = _display_name(path_str)
    try:
        result = os.stat(path_str)
    except OSError as exc:
        raise FileReadError(_stat_error_detail(exc, name)) from exc

    if not stat.S_ISREG(result.st_mode):
        raise FileReadError(f"“{name}”不是可读取的普通文件。")

    return FileInfo(path=os.path.abspath(path_str), name=name, size=result.st_size)


def _read_chunk(stream, chunk_size: int) -> bytes:
    chunk = stream.read(chunk_size)
    if chunk is None:
        return b""
    if not isinstance(chunk, (bytes, bytearray)):
        raise OSError("文件流返回了非字节数据")
    return bytes(chunk)


def _hash_stream(
    stream,
    algorithm: str,
    total: int,
    on_progress: Optional[ProgressCallback],
) -> str:
    hasher = hashlib.new(algorithm)
    read_total = 0
    while True:
        chunk = _read_chunk(stream, CHUNK_SIZE)
        if not chunk:
            break
        read_total += len(chunk)
        hasher.update(chunk)
        if on_progress is not None:
            on_progress(min(read_total, total), total)
    return hasher.hexdigest()


def hash_file(
    path: PathLike,
    algorithm: str,
    on_progress: Optional[ProgressCallback] = None,
) -> str:
    """分段读取任意大小的文件并计算 MD5 / SHA256（小写十六进制）。

    读取与哈希都在固定大小的缓冲区中完成，不限制文件大小。
    """

    normalized = _normalize_algorithm(algorithm)
    info = inspect_file(path)
    try:
        with open(info.path, "rb") as stream:
            return _hash_stream(stream, normalized, info.size, on_progress)
    except EncodeHashError:
        raise
    except OSError as exc:
        raise FileReadError(_read_error_detail(exc, info.name)) from exc


def _encode_stream_base64(
    stream,
    total: int,
    on_progress: Optional[ProgressCallback],
) -> str:
    pieces: list[str] = []
    leftover = b""
    read_total = 0
    while True:
        chunk = _read_chunk(stream, CHUNK_SIZE)
        if not chunk:
            break
        read_total += len(chunk)
        if read_total > MAX_BASE64_FILE_BYTES:
            raise FileTooLargeError(_READ_LIMIT_DETAIL)
        data = leftover + chunk
        cut = len(data) - (len(data) % 3)
        if cut:
            pieces.append(base64.b64encode(data[:cut]).decode("ascii"))
        leftover = data[cut:]
        if on_progress is not None:
            on_progress(min(read_total, total), total)
    if leftover:
        pieces.append(base64.b64encode(leftover).decode("ascii"))
    return "".join(pieces)


def encode_file_base64(
    path: PathLike,
    on_progress: Optional[ProgressCallback] = None,
) -> str:
    """分段读取文件并输出带标准填充、无换行的 Base64 字符串。

    仅支持不超过 5 MB 的文件，避免超大结果文本拖慢界面或耗尽内存。
    """

    info = inspect_file(path)
    if info.size > MAX_BASE64_FILE_BYTES:
        raise FileTooLargeError(_too_large_detail(info.size))
    try:
        with open(info.path, "rb") as stream:
            return _encode_stream_base64(stream, info.size, on_progress)
    except EncodeHashError:
        raise
    except OSError as exc:
        raise FileReadError(_read_error_detail(exc, info.name)) from exc


__all__ = [
    "CHUNK_SIZE",
    "MAX_BASE64_FILE_BYTES",
    "SUPPORTED_HASHES",
    "Base64FormatError",
    "EncodeHashError",
    "FileInfo",
    "FileReadError",
    "FileTooLargeError",
    "TextDecodingError",
    "TextEncodingError",
    "decode_base64_text",
    "decode_base64_to_bytes",
    "decode_base64url_text",
    "encode_base64",
    "encode_base64_text",
    "encode_base64url_text",
    "encode_file_base64",
    "format_file_size",
    "hash_file",
    "hash_text",
    "inspect_file",
]
