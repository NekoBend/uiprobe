"""Which requests of the tools through the pin are marked as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``); a command that starts like an input or an
app start or stop counts as changing even when marked
(tests/adbwire/test_read_only_requests.py, which also checks adbwire's own
source), and so does the vibrate script on a device with stateset's mixin,
which declares it. `READ_ONLY` lists every place in the tools' source that marks a
request read-only, so a new one has to be added here on purpose.
"""

from __future__ import annotations

from pathlib import Path

import uiprobe
from tests.adbwire.test_read_only_requests import computed_marks, read_only_sites

SOURCE_DIR = Path(uiprobe.__file__).parent
SRC = SOURCE_DIR.parent  # src/uiprobe, src/stateset, src/uidrive and src/uicrawl

# (file under src, enclosing function, how many marked requests)
READ_ONLY = {
    ("uiprobe/device/foreground.py", "focused_window"): 3,
    ("uiprobe/device/foreground.py", "identity"): 1,
    ("uiprobe/device/foreground.py", "window_at"): 1,
    ("uiprobe/device/foreground.py", "diagnose_tap_window"): 1,
    ("uiprobe/device/foreground.py", "_component_and_focus"): 3,
    ("uidrive/input.py", "scroll_display"): 1,
    ("uidrive/input.py", "_wheel_supported"): 1,
    ("uiprobe/device/reads.py", "api_level"): 1,
    ("uiprobe/device/reads.py", "is_emulator"): 1,
    ("uiprobe/device/reads.py", "package_uid"): 1,
    ("uiprobe/device/reads.py", "keyboard_shown"): 1,
    ("uiprobe/device/reads.py", "_dump_xml"): 2,
    ("uiprobe/device/reads.py", "_run_uiautomator"): 1,
    ("uiprobe/device/reads.py", "_display_size"): 1,
    ("uiprobe/device/screen.py", "_screenshot_and_display"): 1,
    ("uiprobe/device/screen.py", "_screencap"): 1,
    ("uiprobe/device/screen.py", "home_package"): 1,
    ("uiprobe/device/screen.py", "_launcher_activity"): 1,
}


def _tools_source() -> list[Path]:
    return [
        *SRC.joinpath("uiprobe").rglob("*.py"),
        *SRC.joinpath("stateset").rglob("*.py"),
        *SRC.joinpath("uidrive").rglob("*.py"),
        *SRC.joinpath("uicrawl").rglob("*.py"),
    ]


def test_every_read_only_request_is_listed() -> None:
    assert read_only_sites(_tools_source(), SRC) == READ_ONLY


def test_no_mark_is_computed() -> None:
    # Only the pin forwards its own flags (checked with adbwire's source).
    assert computed_marks(_tools_source(), SRC) == set()
