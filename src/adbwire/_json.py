"""JSON output that is safe to print on a terminal."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Final

__all__ = ["dumps"]

# `json.dumps(ensure_ascii=False)` escapes only U+0000-U+001F, the quote and
# the backslash. Everything else that acts on a terminal or changes how text is
# laid out is escaped here too: DEL, the C1 controls (U+009B is a single-
# character CSI), format characters (bidirectional controls, zero-width
# characters), the line and paragraph separators, unassigned code points.
# Lone surrogates are left alone: text from a device never has any (it is
# decoded with replacement), and the run folder writer relies on them failing
# to encode. Printable text, such as Japanese, stays as it is, and so do the
# zero-width joiner and non-joiner (U+200D, U+200C): emoji sequences and several
# scripts need them, and they neither move the cursor nor reorder text.
_NON_ASCII: Final = re.compile(r"[\x7f-\U0010ffff]")
_JOINERS: Final = frozenset({"\u200c", "\u200d"})
_UNSAFE_CATEGORIES: Final = frozenset({"Cc", "Cf", "Zl", "Zp", "Cn"})


def _escape(match: re.Match[str]) -> str:
    char = match[0]
    if char in _JOINERS or unicodedata.category(char) not in _UNSAFE_CATEGORIES:
        return char
    code = ord(char)
    if code > 0xFFFF:
        code -= 0x10000
        return f"\\u{0xD800 + (code >> 10):04x}\\u{0xDC00 + (code & 0x3FF):04x}"
    return f"\\u{code:04x}"


def dumps(value: object, *, indent: int | None = None, allow_nan: bool = True) -> str:
    """Serialize `value` as JSON, escaping control and format characters as ``\\uXXXX``.

    Other non-ASCII text, such as Japanese, stays readable. The text parses
    back to the same value as plain `json.dumps` would give. Outside strings
    JSON has only ASCII, so every match lies inside a string. With
    `allow_nan` False, NaN and infinite numbers raise `ValueError` (as in
    `json.dumps`) instead of being written as ``NaN`` or ``Infinity``.
    """
    text = json.dumps(value, ensure_ascii=False, indent=indent, allow_nan=allow_nan)
    return _NON_ASCII.sub(_escape, text)
