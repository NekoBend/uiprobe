"""Which requests through the pin may count as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``); a command that starts like an input, an app
start or stop, or the vibrate script counts as changing even when marked.
`READ_ONLY` lists every place in src that marks a request read-only, so a new
one has to be added here on purpose.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import uiprobe
from adbwire.pin import _CHANGING_COMMANDS, _PinMixin

SOURCE_DIR = Path(uiprobe.__file__).parent

# (file under src/uiprobe, enclosing function, how many marked requests)
READ_ONLY = {
    ("device/foreground.py", "focused_window"): 3,
    ("device/foreground.py", "identity"): 1,
    ("device/foreground.py", "window_at"): 1,
    ("device/foreground.py", "diagnose_tap_window"): 1,
    ("device/foreground.py", "_trusted_component"): 3,
    ("device/input.py", "scroll_display"): 1,
    ("device/input.py", "_wheel_supported"): 1,
    ("device/reads.py", "api_level"): 1,
    ("device/reads.py", "is_emulator"): 1,
    ("device/reads.py", "package_uid"): 1,
    ("device/reads.py", "keyboard_shown"): 1,
    ("device/reads.py", "_dump_xml"): 2,
    ("device/reads.py", "_run_uiautomator"): 1,
    ("device/reads.py", "_display_size"): 1,
    ("device/screen.py", "_screenshot_and_display"): 1,
    ("device/screen.py", "_screencap"): 1,
    ("device/screen.py", "home_package"): 1,
    ("device/screen.py", "_launcher_activity"): 1,
}


def _marked(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg == "read_only" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is True
        if keyword.arg == "changing" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is False
    return False


def read_only_sites() -> dict[tuple[str, str], int]:
    found: dict[tuple[str, str], int] = {}
    for path in sorted(SOURCE_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"_shell", "_shell_text", "_call"}
                    and _marked(node)
                ):
                    key = (path.relative_to(SOURCE_DIR).as_posix(), function.name)
                    found[key] = found.get(key, 0) + 1
    return found


def test_every_read_only_request_is_listed() -> None:
    assert read_only_sites() == READ_ONLY


class _Recorder(_PinMixin):
    """Just enough of a pinned device to see how `_shell_text` calls `_call`."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append({"strict": strict, "changing": changing})
        return b""


@pytest.mark.parametrize(
    ("command", "read_only", "changing"),
    [
        ("dumpsys window", True, False),
        ("dumpsys window", False, True),  # unmarked: counts as changing
        ("rm -f /data/local/tmp/x", False, True),
        ("input tap 1 2", True, True),  # the prefix wins over the mark
        ("am force-stop pkg", True, True),
        ("monkey -p pkg 1", True, True),
        (_CHANGING_COMMANDS[3] + "x", True, True),  # the vibrate script
    ],
)
def test_shell_text_counts_unmarked_requests_as_changing(
    command: str, *, read_only: bool, changing: bool
) -> None:
    device = _Recorder()
    device._shell_text(command, read_only=read_only)
    assert device.calls == [{"strict": changing, "changing": changing}]


def test_shell_passes_the_mark_on() -> None:
    device = _Recorder()
    device._shell("getprop ro.kernel.qemu", read_only=True)
    device._shell("getprop ro.kernel.qemu")
    assert device.calls == [
        {"strict": False, "changing": False},
        {"strict": True, "changing": True},
    ]


def test_call_needs_an_explicit_changing() -> None:
    import inspect

    parameter = inspect.signature(_PinMixin._call).parameters["changing"]
    assert parameter.default is inspect.Parameter.empty
