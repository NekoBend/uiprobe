"""Which requests of the tools through the pin are marked as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``); a command that starts like an input or an
app start or stop counts as changing even when marked (adbwire's own tests
check that, and adbwire's source), and so does the vibrate script on a device
with stateset's mixin, which declares it. `READ_ONLY` lists every place in the
tools' source that marks a request read-only, so a new one has to be added here
on purpose.
"""

from __future__ import annotations

from pathlib import Path

import uiprobe
from tests.adbwire.request_checks import computed_marks, read_only_sites

SOURCE_DIR = Path(uiprobe.__file__).parent
SRC = SOURCE_DIR.parent  # src/uiprobe, src/stateset, src/uidrive and src/uicrawl

# (file under src, class and method): how many marked requests
READ_ONLY = {
    ("uiprobe/device/foreground.py", "_ForegroundMixin.focused_window"): 3,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.identity"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.window_at"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.diagnose_tap_window"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin._component_and_focus"): 3,
    ("uidrive/input.py", "_InputMixin.scroll_display"): 1,
    ("uidrive/input.py", "_InputMixin._wheel_supported"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin.api_level"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin.is_emulator"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin.package_uid"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin.keyboard_shown"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin._dump_xml"): 2,
    ("uiprobe/device/reads.py", "_ReadsMixin._run_uiautomator"): 1,
    ("uiprobe/device/reads.py", "_ReadsMixin._display_size"): 1,
    ("uiprobe/device/screen.py", "_ScreenMixin._screenshot_and_display"): 1,
    ("uiprobe/device/screen.py", "_ScreenMixin._screencap"): 1,
    ("uiprobe/device/screen.py", "_ScreenMixin.home_package"): 1,
    ("uiprobe/device/screen.py", "_ScreenMixin._launcher_activity"): 1,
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
    # Only the pin forwards its own flags (adbwire's own tests check that).
    assert computed_marks(_tools_source(), SRC) == {}
