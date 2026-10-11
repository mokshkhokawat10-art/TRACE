"""Binary detection and tolerant text decoding."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

SNIFF_BYTES = 8192

# Ordered so that UTF-32 is checked before UTF-16, because their little-endian BOMs share a prefix.
_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)

# Control bytes that do not occur in normal text. Allowed: \b \t \n \f \r and ESC (ANSI colours).
_ALLOWED_CONTROL = {0x08, 0x09, 0x0A, 0x0C, 0x0D, 0x1B}
_SUSPICIOUS = bytes(b for b in range(32) if b not in _ALLOWED_CONTROL) + b"\x7f"
_BINARY_RATIO = 0.10


@dataclass(frozen=True)
class DecodedText:
    text: str
    encoding: str


def detect_bom(data: bytes) -> str | None:
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return encoding
    return None


def looks_binary(data: bytes) -> bool:
    """Guess whether ``data`` is binary from its first ``SNIFF_BYTES`` bytes.

    A UTF-16/32 byte-order mark means text. Otherwise any NUL byte, or a high
    share of control characters, means binary.
    """
    sample = data[:SNIFF_BYTES]
    if not sample or detect_bom(sample):
        return False
    if b"\x00" in sample:
        return True
    suspicious = len(sample) - len(sample.translate(None, _SUSPICIOUS))
    return suspicious / len(sample) > _BINARY_RATIO


def decode_text(data: bytes) -> DecodedText:
    """Decode bytes, never raising.

    Order: a byte-order mark if present, then strict UTF-8, then Windows-1252,
    then Latin-1. Latin-1 maps every byte, so the last step always succeeds.
    """
    bom_encoding = detect_bom(data)
    if bom_encoding:
        try:
            return DecodedText(data.decode(bom_encoding), bom_encoding)
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8", "cp1252"):
        try:
            return DecodedText(data.decode(encoding), encoding)
        except UnicodeDecodeError:
            continue
    return DecodedText(data.decode("latin-1"), "latin-1")
