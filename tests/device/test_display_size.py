"""The current size of display 0, from ``dumpsys window displays``.

No command here reads it. `uidrive` does, which has a repository of its own, to
scroll without a dump.
"""

from __future__ import annotations

import pytest

from uiprobe.device.parse import _parse_display_size

API24_DISPLAYS = (
    "WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)\n"
    "  Display: mDisplayId=0\n"
    "    init=320x640 160dpi cur=640x320 app=640x320 rng=320x296-640x616\n"
)
# The head of the output on an API 36 emulator, in portrait.
API36_DISPLAYS = (
    "WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)\n"
    "  Display: mDisplayId=0 (organized)\n"
    "    init=320x640 160dpi mMinSizeOfResizeableTaskDp=220 cur=320x640"
    " app=320x640 rng=320x320-640x640\n"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (API24_DISPLAYS, (640, 320)),
        (API36_DISPLAYS, (320, 640)),
        (API24_DISPLAYS.replace("cur=640x320", "cur=320x640"), (320, 640)),
        (API24_DISPLAYS.replace("\n", "\r\n"), (640, 320)),
        ("  Display: mDisplayId=0 extra text\n    init=1x1 cur=10x20\n", (10, 20)),
        ("  Display: mDisplayId=0\n    init=1x1 cur=10x20", (10, 20)),
        (
            "  Display: mDisplayId=1\n    init=1x1 cur=99x99\n"
            "  Display: mDisplayId=0\n    init=1x1 cur=10x20\n"
            "  Display: mDisplayId=2\n    init=1x1 cur=77x77\n",
            (10, 20),
        ),
        (
            "  Display: mDisplayId=0\n  Display: mDisplayId=1\n    init=1x1 cur=9x9\n",
            None,
        ),
        ("  Display: mDisplayId=1\n    init=1x1 cur=9x9\n", None),
        ("  Display: mDisplayId=01\n    init=1x1 cur=9x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=9x9x\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=0x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=32769x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=32768x9\n", (32768, 9)),
        ("  Display: mDisplayId=0x1\n    init=1x1 cur=9x9\n", None),
        ("  Display: mDisplayId=0bad\n    init=1x1 cur=9x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1\n    cur=9x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 app=9x9\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=9x9 cur=8x8\n", None),
        ("  Display: mDisplayId=0\n    init=1x1 cur=9x9 cur=9x9\n", (9, 9)),
        ("", None),
    ],
)
def test_the_size_is_read_from_the_summary_line_of_display_0(text, expected):
    assert _parse_display_size(text) == expected
