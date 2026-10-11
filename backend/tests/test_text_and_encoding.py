from __future__ import annotations

import codecs

import pytest

from app.utils.encoding import decode_text, looks_binary
from app.utils.text import LineIndex, count_lines, first_line


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", 0),
        ("one line without newline", 1),
        ("one line\n", 1),
        ("a\nb", 2),
        ("a\nb\n", 2),
        ("a\r\nb\r\n", 2),
        ("a\rb\r", 2),
        ("\n\n\n", 3),
        ("a\r\n\r\nb", 3),
    ],
)
def test_count_lines(text: str, expected: int) -> None:
    assert count_lines(text) == expected


def test_first_line() -> None:
    assert first_line("#!/bin/sh\necho hi") == "#!/bin/sh"
    assert first_line("#!/bin/sh\r\necho hi") == "#!/bin/sh"
    assert first_line("") == ""


def test_line_index_maps_offsets_to_lines() -> None:
    text = "ab\ncd\n\nef"
    index = LineIndex(text)
    assert index.line_of(0) == 1
    assert index.line_of(text.index("c")) == 2
    assert index.line_of(text.index("e")) == 4


def test_detects_binary_content() -> None:
    assert looks_binary(b"\x7fELF\x02\x01\x01\x00\x00\x00")
    assert looks_binary(bytes(range(256)))
    assert not looks_binary(b"print('hello')\n")
    assert not looks_binary(b"")


def test_utf16_with_bom_is_text_not_binary() -> None:
    data = codecs.BOM_UTF16_LE + "hello\nworld\n".encode("utf-16-le")
    assert not looks_binary(data)
    decoded = decode_text(data)
    assert decoded.text == "hello\nworld\n"
    assert decoded.encoding == "utf-16"


@pytest.mark.parametrize(
    ("data", "text", "encoding"),
    [
        ("héllo".encode(), "héllo", "utf-8"),
        (codecs.BOM_UTF8 + b"x = 1\n", "x = 1\n", "utf-8-sig"),
        ("café".encode("cp1252"), "café", "cp1252"),
        (b"\x81\x8d", "\x81\x8d", "latin-1"),  # undefined in cp1252, so the latin-1 fallback is used
    ],
)
def test_decode_text_falls_back_gracefully(data: bytes, text: str, encoding: str) -> None:
    decoded = decode_text(data)
    assert decoded.text == text
    assert decoded.encoding == encoding
