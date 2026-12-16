"""核心逻辑测试：RFC 4648、UTF-8、哈希、文件分段读取与 Base64 大小上限。"""

from __future__ import annotations

import base64
import hashlib
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from encode_tool import core
from encode_tool.core import (
    CHUNK_SIZE,
    MAX_BASE64_FILE_BYTES,
    Base64FormatError,
    FileReadError,
    FileTooLargeError,
    TextDecodingError,
    TextEncodingError,
    decode_base64_text,
    decode_base64_to_bytes,
    decode_base64url_text,
    encode_base64,
    encode_base64_text,
    encode_base64url_text,
    encode_file_base64,
    format_file_size,
    hash_file,
    hash_text,
    inspect_file,
)

RFC4648_VECTORS = {
    b"": "",
    b"f": "Zg==",
    b"fo": "Zm8=",
    b"foo": "Zm9v",
    b"foob": "Zm9vYg==",
    b"fooba": "Zm9vYmE=",
    b"foobar": "Zm9vYmFy",
}

TEXT_SAMPLES = [
    "",
    "a",
    "abc",
    "=",
    "==",
    "a=b==c",
    "你好，世界",
    "line1\nline2\r\nline3\ttab",
    "emoji 😀🚀✨",
    "混合 Mixed 123 !@#$%^&*()[]{}<>",
    "末尾有等号=",
    "=开头有等号",
    "中间=有=等号",
    "nul\x00inside",
    "ÀÉÎÕÜ àéîõü ß 中文 العربية русский",
]


class TestConstants(unittest.TestCase):
    def test_limits_and_chunk_size(self):
        self.assertEqual(MAX_BASE64_FILE_BYTES, 5 * 1024 * 1024)
        self.assertEqual(CHUNK_SIZE, 64 * 1024)

    def test_format_file_size(self):
        self.assertEqual(format_file_size(0), "0 B")
        self.assertEqual(format_file_size(1023), "1023 B")
        self.assertEqual(format_file_size(1024), "1.00 KB")
        self.assertEqual(format_file_size(MAX_BASE64_FILE_BYTES), "5.00 MB")
        self.assertEqual(format_file_size(1024**2), "1.00 MB")
        self.assertEqual(format_file_size(1024**3), "1.00 GB")
        self.assertEqual(format_file_size(int(2.5 * 1024**3)), "2.50 GB")
        self.assertEqual(format_file_size(1024**4), "1.00 TB")


class TestBase64Vectors(unittest.TestCase):
    def test_rfc4648_encode_vectors(self):
        for raw, expected in RFC4648_VECTORS.items():
            with self.subTest(raw=raw):
                self.assertEqual(encode_base64(raw), expected)
                self.assertEqual(encode_base64(raw, urlsafe=True), expected.rstrip("="))

    def test_rfc4648_decode_vectors_with_all_padding_variants(self):
        for raw, encoded in RFC4648_VECTORS.items():
            variants = {encoded, encoded.rstrip("=")}
            if encoded.endswith("=="):
                variants.add(encoded[:-1])
            if encoded.endswith("="):
                variants.add(encoded[:-1])
            for variant in variants:
                with self.subTest(raw=raw, variant=variant):
                    self.assertEqual(decode_base64_to_bytes(variant), raw)
                    self.assertEqual(
                        decode_base64_to_bytes(
                            variant + "=" * ((4 - len(variant) % 4) % 4), urlsafe=True
                        ),
                        raw,
                    )

    def test_urlsafe_alphabet_and_no_padding(self):
        for raw in (b"\xfb\xff\xff", b"\xff\xff\xfb", b"\xfb\xff", b"\xff\xfb"):
            with self.subTest(raw=raw):
                standard = base64.b64encode(raw).decode("ascii")
                url = encode_base64(raw, urlsafe=True)
                self.assertNotIn("=", url)
                self.assertNotIn("+", url)
                self.assertNotIn("/", url)
                self.assertEqual(
                    url, standard.replace("+", "-").replace("/", "_").rstrip("=")
                )
                self.assertEqual(decode_base64_to_bytes(url, urlsafe=True), raw)
                self.assertEqual(
                    decode_base64_to_bytes(
                        url + "=" * ((4 - len(url) % 4) % 4), urlsafe=True
                    ),
                    raw,
                )

        encoded = encode_base64(b"\xfb\xff\xff", urlsafe=True)
        self.assertEqual(encoded, "-___")
        self.assertEqual(encode_base64(b"\xfb\xff\xff"), "+///")
        self.assertEqual(decode_base64_to_bytes("+///"), b"\xfb\xff\xff")
        self.assertEqual(decode_base64_to_bytes("-___", urlsafe=True), b"\xfb\xff\xff")

    def test_standard_padding_is_kept(self):
        for size in range(0, 40):
            raw = b"x" * size
            encoded = encode_base64(raw)
            self.assertEqual(len(encoded) % 4, 0)
            self.assertEqual(encoded, base64.b64encode(raw).decode("ascii"))
            if size % 3:
                self.assertTrue(encoded.endswith("="))
            else:
                self.assertFalse(encoded.endswith("="))

    def test_text_encode_matches_reference_for_samples(self):
        for text in TEXT_SAMPLES:
            raw = text.encode("utf-8")
            with self.subTest(text=text):
                self.assertEqual(
                    encode_base64_text(text), base64.b64encode(raw).decode("ascii")
                )
                self.assertEqual(
                    encode_base64url_text(text),
                    base64.urlsafe_b64encode(raw).decode("ascii").rstrip("="),
                )

    def test_text_roundtrip_and_padding_variants(self):
        for text in TEXT_SAMPLES:
            with self.subTest(text=text):
                encoded = encode_base64_text(text)
                self.assertEqual(decode_base64_text(encoded), text)
                self.assertEqual(decode_base64_text(encoded.rstrip("=")), text)
                if encoded.endswith("=="):
                    self.assertEqual(decode_base64_text(encoded[:-1]), text)
                if encoded.endswith("="):
                    self.assertEqual(decode_base64_text(encoded[:-1]), text)
                self.assertEqual(decode_base64_text("  \n" + encoded + "\t "), text)

                url_encoded = encode_base64url_text(text)
                self.assertNotIn("=", url_encoded)
                self.assertEqual(decode_base64url_text(url_encoded), text)
                padded = url_encoded + "=" * ((4 - len(url_encoded) % 4) % 4)
                self.assertEqual(decode_base64url_text(padded), text)
                if padded.endswith("=="):
                    self.assertEqual(decode_base64url_text(padded[:-1]), text)

    def test_random_unicode_roundtrip(self):
        rng = random.Random(20261215)
        alphabet = (
            list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
            + list("=+/_- \n\t中文测试你好世界😀🚀éüßЖ")
            + ["\u0000", "\u007f", "\u4e2d", "\U0001f600"]
        )
        for _ in range(300):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 80)))
            with self.subTest(text=text):
                self.assertEqual(decode_base64_text(encode_base64_text(text)), text)
                self.assertEqual(
                    decode_base64url_text(encode_base64url_text(text)), text
                )

    def test_uuid_like_and_binary_text_marks(self):
        values = [
            "550e8400-e29b-41d4-a716-446655440000",
            "https://example.com/a?b=c&d=e#frag",
            "user:pass=word==",
            '{"key": "value=", "中文": [1, 2, 3]}',
        ]
        for text in values:
            self.assertEqual(decode_base64_text(encode_base64_text(text)), text)
            self.assertEqual(decode_base64url_text(encode_base64url_text(text)), text)

    def test_whitespace_only_and_empty_decode_to_empty(self):
        self.assertEqual(decode_base64_to_bytes(""), b"")
        self.assertEqual(decode_base64_to_bytes("   \n\t"), b"")
        self.assertEqual(decode_base64_text(" \n "), "")
        self.assertEqual(decode_base64url_text("\t"), "")
        self.assertEqual(decode_base64url_text(""), "")

    def test_non_canonical_pad_bits_are_accepted(self):
        # RFC 4648 允许解码器拒绝非零填充位；本工具选择兼容解析，数据本身不变。
        self.assertEqual(decode_base64_to_bytes("YR=="), b"a")
        self.assertEqual(decode_base64_to_bytes("YWJ"), b"ab")


class TestBase64Validation(unittest.TestCase):
    def test_standard_rejects_illegal_characters(self):
        cases = [
            "@@@@",
            "QUJD!",
            "QU JD",
            "QU\nJD",
            "QU\r\nJD",
            "QU\tJD",
            "QUJD?",
            "你好",
            "-___",
            "-_8",
        ]
        for value in cases:
            with self.subTest(value=value):
                with self.assertRaises(Base64FormatError):
                    decode_base64_text(value)

    def test_url_rejects_characters_outside_url_alphabet(self):
        cases = ["++//", "+/8=", "QUJD!", "QU JD", "QU\nJD", "_-@", "Zg==="]
        for value in cases:
            with self.subTest(value=value):
                with self.assertRaises(Base64FormatError):
                    decode_base64url_text(value)

    def test_illegal_chars_in_every_alphabet_are_found(self):
        for char in "!@#$%^&*()[]{}<>?,.;:'\"\\|`~ \n\t":
            with self.subTest(char=char):
                with self.assertRaises(Base64FormatError):
                    decode_base64_text("QU" + char + "JD")

    def test_wrong_padding_and_lengths_are_rejected(self):
        with self.assertRaises(Base64FormatError):
            decode_base64_text("A")
        with self.assertRaises(Base64FormatError):
            decode_base64_text("QUJDA")

        # 无填充、长度除以 4 余 2 或 3 时可以自动补全；余 1 才非法。
        self.assertEqual(decode_base64_to_bytes("QUJDAA"), b"ABC\x00")
        for bad in ["A", "AAAAA", "AAAAAAAAA", "Q", "QUJDA"]:
            with self.subTest(bad=bad):
                with self.assertRaises(Base64FormatError):
                    decode_base64_text(bad)
                with self.assertRaises(Base64FormatError):
                    decode_base64url_text(bad)

        for bad in [
            "=",
            "==",
            "===",
            "====",
            "Q===",
            "QUJD=",
            "QUJD==",
            "QUJD===",
            "QUJD====",
            "QUJD=A",
            "=QUJD",
            "QU=JD",
            "Zg====",
            "Zg===",
            "Zm8==",
            "Zm9v=",
        ]:
            with self.subTest(bad=bad):
                with self.assertRaises(Base64FormatError):
                    decode_base64_text(bad)

    def test_url_accepts_all_valid_padding_levels(self):
        self.assertEqual(decode_base64url_text("Zg"), "f")
        self.assertEqual(decode_base64url_text("Zg="), "f")
        self.assertEqual(decode_base64url_text("Zg=="), "f")
        self.assertEqual(decode_base64url_text("Zm8"), "fo")
        self.assertEqual(decode_base64url_text("Zm8="), "fo")
        self.assertEqual(decode_base64url_text("Zm9v"), "foo")
        for bad in ["Zg===", "Zg====", "Zm8==", "Zm9v=", "=", "===="]:
            with self.subTest(bad=bad):
                with self.assertRaises(Base64FormatError):
                    decode_base64url_text(bad)

    def test_error_messages_are_chinese_and_specific(self):
        with self.assertRaises(Base64FormatError) as ctx:
            decode_base64_text("QU@JD")
        self.assertIn("包含非法字符“@”", str(ctx.exception))
        self.assertIn("仅支持", str(ctx.exception))

        with self.assertRaises(Base64FormatError) as ctx:
            decode_base64_text("QU\nJD")
        self.assertIn("换行符", str(ctx.exception))

        with self.assertRaises(Base64FormatError) as ctx:
            decode_base64_text("QUJD=")
        self.assertIn("填充符", str(ctx.exception))

        with self.assertRaises(Base64FormatError) as ctx:
            decode_base64_text("A")
        self.assertIn("余 1", str(ctx.exception))

        with self.assertRaises(Base64FormatError) as ctx:
            decode_base64url_text("+/8=")
        self.assertIn("Base64URL", str(ctx.exception))

    def test_invalid_utf8_payload_raises_text_decoding_error(self):
        for raw in (b"\xff\xfe\x00", b"\x80", b"\xc3\x28", b"\xed\xa0\x80"):
            standard = base64.b64encode(raw).decode("ascii")
            url = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
            cases = [
                (decode_base64_text, standard),
                (decode_base64_text, standard.rstrip("=")),
                (decode_base64url_text, url),
                (decode_base64url_text, url + "=" * ((4 - len(url) % 4) % 4)),
            ]
            for decoder, value in cases:
                with self.subTest(raw=raw, decoder=decoder.__name__, value=value):
                    with self.assertRaises(TextDecodingError) as ctx:
                        decoder(value)
                    self.assertIn("UTF-8", str(ctx.exception))
                    self.assertIn("无法还原", str(ctx.exception))

    def test_surrogate_text_cannot_be_encoded(self):
        with self.assertRaises(TextEncodingError):
            encode_base64_text("\ud800")
        with self.assertRaises(TextEncodingError):
            encode_base64url_text("x\udc00")
        with self.assertRaises(TextEncodingError):
            hash_text("\ud800", "md5")

    def test_bad_argument_types(self):
        with self.assertRaises(TypeError):
            decode_base64_text(b"Zm9v")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            encode_base64("text")  # type: ignore[arg-type]


class TestHashText(unittest.TestCase):
    def test_known_vectors(self):
        self.assertEqual(hash_text("", "md5"), "d41d8cd98f00b204e9800998ecf8427e")
        self.assertEqual(hash_text("abc", "md5"), "900150983cd24fb0d6963f7d28e17f72")
        self.assertEqual(
            hash_text("", "sha256"),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        self.assertEqual(
            hash_text("abc", "sha256"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )

    def test_matches_hashlib_for_unicode(self):
        for text in TEXT_SAMPLES:
            raw = text.encode("utf-8")
            with self.subTest(text=text):
                for algorithm in ("md5", "sha256", "MD5", "SHA256", "SHA-256"):
                    with self.subTest(algorithm=algorithm):
                        expected = hashlib.new(
                            algorithm.lower().replace("-", ""), raw
                        ).hexdigest()
                        self.assertEqual(hash_text(text, algorithm), expected)

    def test_output_is_lowercase_hex_of_correct_length(self):
        for algorithm, length in (("md5", 32), ("sha256", 64)):
            value = hash_text("中文 abc ==", algorithm)
            self.assertEqual(len(value), length)
            self.assertEqual(value, value.lower())
            self.assertRegex(value, r"^[0-9a-f]+$")

    def test_unknown_algorithm_rejected(self):
        for algorithm in ("sha1", "sha512", "md4", "", "not-a-hash", "SHA3-256"):
            with self.subTest(algorithm=algorithm):
                with self.assertRaises(ValueError):
                    hash_text("abc", algorithm)


class TestFileProcessing(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="encodehash_test_")
        self.root = Path(self._tmp.name)
        self.rng = random.Random(20261215)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, data: bytes, name: str = "sample.bin") -> Path:
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_file_info_and_relative_path_handling(self):
        data = b"hello file \x00\x01\xff"
        path = self._write(data, "中文 名称 (1).bin")
        info = inspect_file(path)
        self.assertEqual(info.size, len(data))
        self.assertEqual(info.name, "中文 名称 (1).bin")
        self.assertTrue(Path(info.path).is_absolute())
        self.assertEqual(Path(info.path), path.resolve())
        self.assertEqual(inspect_file(str(path)), info)

    def test_hashes_and_base64_match_reference_for_many_sizes(self):
        sizes = [
            0,
            1,
            2,
            3,
            4,
            5,
            62,
            63,
            64,
            65,
            4095,
            4096,
            4097,
            65535,
            65536,
            65537,
            65538,
            131071,
            200003,
        ]
        for size in sizes:
            data = self.rng.randbytes(size)
            path = self._write(data)
            expected_md5 = hashlib.md5(data).hexdigest()
            expected_sha256 = hashlib.sha256(data).hexdigest()
            expected_b64 = base64.b64encode(data).decode("ascii")
            for chunk_size in (7, 64, 65536):
                with self.subTest(size=size, chunk_size=chunk_size):
                    progress: list[tuple[int, int]] = []
                    with mock.patch.object(core, "CHUNK_SIZE", chunk_size):
                        self.assertEqual(
                            hash_file(
                                path, "md5", lambda d, t: progress.append((d, t))
                            ),
                            expected_md5,
                        )
                        self.assertEqual(hash_file(path, "SHA-256"), expected_sha256)

                        progress.clear()
                        encoded = encode_file_base64(
                            path, lambda d, t: progress.append((d, t))
                        )
                        self.assertEqual(encoded, expected_b64)
                        self.assertNotIn("\n", encoded)
                        self.assertEqual(base64.b64decode(encoded, validate=True), data)

                        if size:
                            self.assertEqual(progress[-1], (size, size))
                            self.assertEqual(progress, sorted(progress))
                            # 每读到一段数据就上报一次进度，证明是分段读取。
                            self.assertEqual(
                                len(progress), (size + chunk_size - 1) // chunk_size
                            )
                        else:
                            self.assertEqual(progress, [])

    def test_exactly_five_mb_is_allowed_for_base64_and_hashing(self):
        path = self.root / "exact-5mb.bin"
        data = b"\x00" * MAX_BASE64_FILE_BYTES
        path.write_bytes(data)
        self.assertEqual(inspect_file(path).size, MAX_BASE64_FILE_BYTES)
        self.assertEqual(hash_file(path, "md5"), hashlib.md5(data).hexdigest())
        self.assertEqual(hash_file(path, "sha256"), hashlib.sha256(data).hexdigest())
        encoded = encode_file_base64(path)
        self.assertEqual(encoded, base64.b64encode(data).decode("ascii"))
        self.assertEqual(len(encoded), (MAX_BASE64_FILE_BYTES // 3) * 4 + 4)
        self.assertTrue(encoded.endswith("="))
        self.assertEqual(base64.b64decode(encoded, validate=True), data)

    def test_base64_limit_rejects_five_mb_plus_one_before_open(self):
        path = self.root / "too-big-for-base64.bin"
        with open(path, "wb") as stream:
            stream.truncate(MAX_BASE64_FILE_BYTES + 1)
        self.assertEqual(path.stat().st_size, MAX_BASE64_FILE_BYTES + 1)
        # 选中 / 检查文件本身不受大小限制。
        self.assertEqual(inspect_file(path).size, MAX_BASE64_FILE_BYTES + 1)

        with self.assertRaises(FileTooLargeError) as ctx:
            encode_file_base64(path)
        message = str(ctx.exception)
        self.assertIn(f"{MAX_BASE64_FILE_BYTES + 1:,}", message)
        self.assertIn("5 MB", message)
        self.assertIn("Base64", message)
        self.assertIn("拒绝转换", message)

        with mock.patch("builtins.open") as mocked_open:
            with self.assertRaises(FileTooLargeError):
                encode_file_base64(path)
            mocked_open.assert_not_called()

    def test_hash_file_has_no_size_limit(self):
        # 超过 Base64 上限 5 MB 以上，仍可分段计算指纹。
        size = MAX_BASE64_FILE_BYTES + 5 * CHUNK_SIZE + 123
        path = self.root / "large-for-hash.bin"
        with open(path, "wb") as stream:
            stream.truncate(size)
        expected_sha256 = hashlib.sha256(b"\x00" * size).hexdigest()
        expected_md5 = hashlib.md5(b"\x00" * size).hexdigest()

        progress: list[tuple[int, int]] = []
        self.assertEqual(
            hash_file(
                path, "sha256", lambda done, total: progress.append((done, total))
            ),
            expected_sha256,
        )
        self.assertEqual(hash_file(path, "MD5"), expected_md5)
        self.assertEqual(progress[-1], (size, size))
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(len(progress), (size + CHUNK_SIZE - 1) // CHUNK_SIZE)
        self.assertEqual(inspect_file(path).size, size)
        # 同一个文件转 Base64 仍会被拒绝。
        with self.assertRaises(FileTooLargeError):
            encode_file_base64(path)

    def test_missing_directory_and_invalid_paths(self):
        missing = self.root / "不存在的文件.bin"
        with self.assertRaises(FileReadError) as ctx:
            inspect_file(missing)
        self.assertIn("找不到文件", str(ctx.exception))
        self.assertIn("不存在的文件.bin", str(ctx.exception))

        with self.assertRaises(FileReadError) as ctx:
            inspect_file(self.root)
        self.assertIn("不是可读取的普通文件", str(ctx.exception))

        for bad_path in ("", None, 123):
            with self.subTest(path=bad_path):
                with self.assertRaises(FileReadError):
                    inspect_file(bad_path)  # type: ignore[arg-type]

    def test_open_permission_error_maps_to_read_failure(self):
        path = self._write(b"abc")
        with mock.patch("builtins.open", side_effect=PermissionError(13, "denied")):
            with self.assertRaises(FileReadError) as ctx:
                hash_file(path, "md5")
            self.assertIn("没有权限", str(ctx.exception))
            with self.assertRaises(FileReadError) as ctx:
                encode_file_base64(path)
            self.assertIn("没有权限", str(ctx.exception))

    def test_read_error_maps_to_read_failure(self):
        path = self._write(b"abc")
        failing_stream = mock.MagicMock()
        failing_stream.__enter__.return_value = failing_stream
        failing_stream.read.side_effect = OSError(5, "I/O error")
        with mock.patch("builtins.open", return_value=failing_stream):
            with self.assertRaises(FileReadError) as ctx:
                hash_file(path, "sha256")
            self.assertIn("读取文件", str(ctx.exception))
            self.assertIn("损坏", str(ctx.exception))

    def test_utf8_file_path_with_spaces(self):
        path = self._write("内容".encode("utf-8"), "报告 final.txt")
        self.assertEqual(
            encode_file_base64(path), base64.b64encode("内容".encode()).decode()
        )
        self.assertEqual(hash_file(str(path), "sha256"), hash_file(path, "SHA256"))

    def test_unknown_algorithm_for_file(self):
        path = self._write(b"abc")
        with self.assertRaises(ValueError):
            hash_file(path, "sha1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
