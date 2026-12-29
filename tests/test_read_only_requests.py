"""uiprobe sends reads only: every request it makes through the pin is marked so.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``); a command that starts like an input or an
app start or stop counts as changing even when marked (adbwire's own tests
check that, and adbwire's source), and so does one with a prefix that a tool built
on uiprobe declares. `READ_ONLY` lists every place in the source that marks a
request read-only, so a new one has to be added here on purpose. No request is
left unmarked, and the adb client is used only inside a marked `_call`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import uiprobe
from tests.adbwire.request_checks import (
    _marked,
    _requests,
    _scopes,
    computed_marks,
    read_only_sites,
)

SOURCE_DIR = Path(uiprobe.__file__).parent
SRC = SOURCE_DIR.parent

# (file under src, class and method): how many marked requests
READ_ONLY = {
    ("uiprobe/device/foreground.py", "_ForegroundMixin.focused_window"): 3,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.identity"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.window_at"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin.diagnose_tap_window"): 1,
    ("uiprobe/device/foreground.py", "_ForegroundMixin._component_and_focus"): 3,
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


def _source() -> list[Path]:
    files = list(SOURCE_DIR.rglob("*.py"))
    assert len(files) > 20
    return files


def test_every_read_only_request_is_listed() -> None:
    assert read_only_sites(_source(), SRC) == READ_ONLY


def test_no_mark_is_computed() -> None:
    # Only the pin forwards its own flags (adbwire's own tests check that).
    assert computed_marks(_source(), SRC) == {}


def changing_sites(files: list[Path], base: Path) -> list[tuple[str, str, int]]:
    """(file, scope, line) of each request that is not marked read-only, and of
    each use of a `_client` outside a marked `_call`: such a request would go out
    without the checks of the pin."""
    found = []
    for file, scope, nodes in _scopes(files, base):
        calls = list(_requests(nodes))
        found += [(file, scope, call.lineno) for call in calls if not _marked(call)]
        inside = {
            node
            for call in calls
            if isinstance(call.func, ast.Attribute)
            and call.func.attr == "_call"
            and _marked(call)
            for node in ast.walk(call)
        }
        found += [
            (file, scope, node.lineno)
            for node in nodes
            if isinstance(node, ast.Attribute)
            and node.attr == "_client"
            and node not in inside
        ]
    return sorted(found)


def test_uiprobe_sends_no_request_that_changes_the_device() -> None:
    assert changing_sites(_source(), SRC) == []


def test_each_kind_of_changing_request_is_found(tmp_path: Path) -> None:
    source = """\
class Mixin:
    def marked(self):
        self._shell("a", read_only=True)
        self._call(lambda pin: self._client.exec_out("a"), changing=False)

    def tap(self):
        self._shell_text("input tap 1 2")
        self._shell("rm x", read_only=False)
        self._call(lambda pin: self._client.shell("a"), changing=True)
        self._client.push("serial", "path", b"")
        client = self._client
        self._shell(self._client.x, read_only=True)
"""
    path = tmp_path / "mixin.py"
    path.write_text(source, encoding="utf-8")
    # A `_call` that changes is found twice: itself, and the client in it.
    assert changing_sites([path], tmp_path) == [
        ("mixin.py", "Mixin.tap", line) for line in (7, 8, 9, 9, 10, 11, 12)
    ]
