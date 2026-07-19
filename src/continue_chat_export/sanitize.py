"""Byte-level sanitization of Continue exports (NUL / UTF-16-LE / ANSI)."""

from __future__ import annotations

import re
from dataclasses import dataclass


_ANSI_RE = re.compile(
    r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))"
)


@dataclass(frozen=True)
class SanitizeStats:
    bytes_in: int
    bytes_out: int
    nulls_removed: int
    ansi_removed: int
    utf16_runs_decoded: int
    controls_stripped: int


def _decode_mixed_utf8_utf16le(raw: bytes) -> tuple[str, int]:
    """Decode mostly-UTF-8 blobs that embed UTF-16-LE ASCII runs (NUL high bytes)."""
    out: list[str] = []
    i = 0
    n = len(raw)
    utf16_runs = 0
    while i < n:
        # UTF-16-LE ASCII-ish run: X\0 Y\0 with printable X,Y
        if (
            i + 3 < n
            and raw[i + 1] == 0
            and raw[i + 3] == 0
            and 32 <= raw[i] < 127
            and 32 <= raw[i + 2] < 127
        ):
            j = i
            while j + 1 < n and raw[j + 1] == 0:
                # allow any low byte including CR/LF/TAB/NUL low
                j += 2
            chunk = raw[i:j]
            try:
                out.append(chunk.decode("utf-16-le"))
                utf16_runs += 1
                i = j
                continue
            except UnicodeDecodeError:
                pass

        b = raw[i]
        if b < 0x80:
            out.append(chr(b))
            i += 1
        elif (b & 0xE0) == 0xC0 and i + 1 < n:
            try:
                out.append(raw[i : i + 2].decode("utf-8"))
            except UnicodeDecodeError:
                out.append("\ufffd")
            i += 2
        elif (b & 0xF0) == 0xE0 and i + 2 < n:
            try:
                out.append(raw[i : i + 3].decode("utf-8"))
            except UnicodeDecodeError:
                out.append("\ufffd")
            i += 3
        elif (b & 0xF8) == 0xF0 and i + 3 < n:
            try:
                out.append(raw[i : i + 4].decode("utf-8"))
            except UnicodeDecodeError:
                out.append("\ufffd")
            i += 4
        else:
            out.append("\ufffd")
            i += 1
    return "".join(out), utf16_runs


def sanitize_bytes(raw: bytes) -> tuple[str, SanitizeStats]:
    """Return clean UTF-8 text and stats. Guarantees no U+0000 in output."""
    bytes_in = len(raw)
    nulls_in = raw.count(0)

    text, utf16_runs = _decode_mixed_utf8_utf16le(raw)
    nulls_after_decode = text.count("\x00")
    text = text.replace("\x00", "")

    text2, n_ansi = _ANSI_RE.subn("", text)

    controls = 0
    cleaned_chars: list[str] = []
    for ch in text2:
        o = ord(ch)
        if ch in "\n\r\t" or o >= 32:
            cleaned_chars.append(ch)
        else:
            controls += 1
    text3 = "".join(cleaned_chars)
    text3 = text3.replace("\r\n", "\n").replace("\r", "\n")

    # Final hard guarantee for LanguageServer / editors
    if "\x00" in text3:
        text3 = text3.replace("\x00", "")

    out_bytes = text3.encode("utf-8")
    stats = SanitizeStats(
        bytes_in=bytes_in,
        bytes_out=len(out_bytes),
        nulls_removed=nulls_in + nulls_after_decode,
        ansi_removed=n_ansi,
        utf16_runs_decoded=utf16_runs,
        controls_stripped=controls,
    )
    return text3, stats


def sanitize_file_text(path_bytes: bytes) -> tuple[str, SanitizeStats]:
    return sanitize_bytes(path_bytes)
