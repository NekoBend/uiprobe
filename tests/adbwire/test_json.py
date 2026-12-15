"""The JSON helper (`adbwire._json.dumps`): readable text, no raw controls.

Control and format characters, the line and paragraph separators and
unassigned code points are escaped as ``\\uXXXX``; other text, such as
Japanese, stays as it is, and the text parses back to the same value. The
tools check their own JSON output with the code points listed here.
"""

from __future__ import annotations

import json

import pytest

from adbwire._json import dumps

ESCAPED_RANGES = [
    (0x7F, 0x9F),
    (0x061C, 0x061C),
    (0x200E, 0x200F),
    (0x2028, 0x2029),
    (0x202A, 0x202E),
    (0x2066, 0x2069),
    (0x206A, 0x206F),
]
ESCAPED_CODE_POINTS = [
    code for low, high in ESCAPED_RANGES for code in range(low, high + 1)
]
# Neighbours of the ranges, and text, that must stay as they are in JSON.
PLAIN_CHARS = ["\u00a0", "\u00a1", "\u200c", "\u200d", "\u2030", "\u3042", "a", "~"]


def test_json_helper_keeps_readable_text_and_round_trips():
    data = {"ja": "ようこそ", "mixed": "ログイン\x9b2J\u2028", "n": [1, None]}
    out = dumps(data)
    assert "ようこそ" in out
    assert "ログイン" in out
    assert json.loads(out) == data
    assert dumps(data, indent=1).startswith("{\n ")


@pytest.mark.parametrize("code", ESCAPED_CODE_POINTS, ids=hex)
def test_json_helper_escapes_every_unsafe_code_point(code):
    char = chr(code)
    data = {"k": f"a{char}b", char: [char]}
    out = dumps(data)
    assert char not in out
    assert f"\\u{code:04x}" in out
    assert out.count(f"\\u{code:04x}") == 3
    assert json.loads(out) == data
    assert json.loads(dumps(data, indent=2)) == data


@pytest.mark.parametrize("char", PLAIN_CHARS, ids=lambda c: hex(ord(c)))
def test_json_helper_leaves_neighbouring_characters_alone(char):
    data = {"k": f"a{char}b"}
    out = dumps(data)
    assert f"a{char}b" in out
    assert "\\u" not in out
    assert json.loads(out) == data


@pytest.mark.parametrize(
    ("text", "escaped"),
    [
        ("\u206a", "\\u206a"),
        ("\u200b", "\\u200b"),
        ("\x7f\x9b", "\\u007f\\u009b"),
        ("\u2028\u2029", "\\u2028\\u2029"),
        ("\U000e0001", "\\udb40\\udc01"),
        ("\u0378", "\\u0378"),
    ],
)
def test_json_escapes_format_and_unassigned_characters(text, escaped):
    out = dumps({"k": text})
    assert out == f'{{"k": "{escaped}"}}'
    assert json.loads(out) == {"k": text}


def test_json_keeps_printable_text_as_it_is():
    value = {"k": "ログイン \u00e9 \u00a0 \u200d \U0001f600"}
    assert dumps(value) == json.dumps(value, ensure_ascii=False)
