"""Which requests through the pin may count as reads, with adbwire alone.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``); a command that starts like an input or an app
start or stop counts as changing even when marked. (stateset's vibrate script
is declared by stateset's own mixin, not by adbwire.)
adbwire marks no request read-only itself, and the only marks it does not
write as a literal are the pin's own forwarding of its flags. The tools list
their own marks in their tests, with the scanners in request_checks.py.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

import adbwire
from adbwire.pin import _PinMixin

from .request_checks import computed_marks, read_only_sites

# The source of adbwire, and the folder its paths are named from.
ADBWIRE = Path(adbwire.__file__).parent

# The start of stateset's vibrate script, written out: not in adbwire's floor.
VIBRATE_START = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)

# The only marks that are not literal: the pin hands its own flags on.
FORWARDING = {
    ("adbwire/pin.py", "_shell", "read_only"),
    ("adbwire/pin.py", "_shell_text", "changing"),
}


def test_adbwire_marks_no_request_read_only() -> None:
    assert read_only_sites(ADBWIRE.rglob("*.py"), ADBWIRE.parent) == {}


def test_no_mark_is_computed_except_the_pins_own_forwarding() -> None:
    assert computed_marks(ADBWIRE.rglob("*.py"), ADBWIRE.parent) == FORWARDING


def test_an_unmarked_request_counts_as_changing_by_default() -> None:
    device = _Recorder()
    device._shell_text("dumpsys window")
    assert device.calls == [{"strict": True, "changing": True}]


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
        (VIBRATE_START + "x", True, False),  # stateset's script: a bare pin reads
        (VIBRATE_START + "x", False, True),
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
    parameter = inspect.signature(_PinMixin._call).parameters["changing"]
    assert parameter.default is inspect.Parameter.empty
