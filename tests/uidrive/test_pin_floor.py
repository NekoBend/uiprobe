"""The floor of the pin on `uidrive.Device`.

A shell request whose command starts with an entry of the fixed floor of
`adbwire.pin` (written out below), or with a prefix that a class of the device
declares in `_CHANGING_PREFIXES`, counts as changing even when the caller
marks it read-only. The two input mixins declare ``input ``, only in their
class bodies, and every request that the input methods send unmarked starts
with what the sending mixin declares, so a new command that a mixin forgets to
declare fails here.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import uidrive
from adbwire.pin import _class_floor, _PinMixin
from tests.fake_device import El, FakeAndroid, Screen
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

UIDRIVE_DIR = Path(uidrive.__file__).parent

FIXED = ("input ", "monkey ", "am ")
DECLARED = {_InputMixin: ("input ",), _ClipboardMixin: ("input ",)}

SERIAL = "emulator-5554"
SHOP = "com.example.shop"


def _recording(cls: type) -> type:
    """`cls` with just enough to see how a shell request is classified."""

    def __init__(self) -> None:  # noqa: N807
        self.calls = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append((strict, changing))
        return b""

    return type("Recording", (cls,), {"__init__": __init__, "_call": _call})


def test_the_mixins_declare_that_they_send_input() -> None:
    for mixin, prefixes in DECLARED.items():
        assert vars(mixin)["_CHANGING_PREFIXES"] == prefixes, mixin.__name__
    declaring = {
        klass for klass in uidrive.Device.__mro__ if "_CHANGING_PREFIXES" in vars(klass)
    }
    assert declaring == {_PinMixin, *DECLARED}


def _writes(node: ast.AST, name: str) -> bool:
    """Whether `node` itself stores or deletes `name`."""
    if isinstance(node, ast.Name | ast.Attribute):
        written = node.id if isinstance(node, ast.Name) else node.attr
        return written == name and isinstance(node.ctx, ast.Store | ast.Del)
    if isinstance(node, ast.Subscript):
        key = node.slice
        return (
            isinstance(node.ctx, ast.Store | ast.Del)
            and isinstance(key, ast.Constant)
            and key.value == name
        )
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"setattr", "delattr"}
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == name
    )


def writes(source: str, name: str) -> list[str]:
    """Return, for each place in `source` that writes `name`, the class or
    function that encloses it."""
    found: list[str] = []

    def visit(node: ast.AST, scope: str) -> None:
        if _writes(node, name):
            found.append(scope)
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            scope = node.name
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), "<module>")
    return found


def written_in_the_package(name: str) -> set[tuple[str, str]]:
    files = sorted(UIDRIVE_DIR.rglob("*.py"))
    assert len(files) > 10, files
    return {
        (path.relative_to(UIDRIVE_DIR).as_posix(), scope)
        for path in files
        for scope in writes(path.read_text(encoding="utf-8"), name)
    }


def test_prefixes_are_declared_only_in_the_two_class_bodies() -> None:
    assert written_in_the_package("_CHANGING_PREFIXES") == {
        ("input.py", "_InputMixin"),
        ("clipboard.py", "_ClipboardMixin"),
    }


def test_no_floor_is_stored() -> None:
    # The floor is worked out at every request, never kept.
    assert written_in_the_package("_floor") == set()


@pytest.mark.parametrize(
    "source",
    [
        "_floor = ()",
        "class A:\n    _floor: tuple = ()",
        "def f(self):\n    self._floor = ()",
        "def f(self):\n    del self._floor",
        "def f(self):\n    setattr(self, '_floor', ())",
        "def f(self):\n    vars(self)['_floor'] = ()",
    ],
)
def test_the_write_checker_sees_each_form(source: str) -> None:
    assert writes(source, "_floor"), source


def test_the_device_has_the_fixed_floor_and_nothing_more() -> None:
    assert _class_floor(uidrive.Device) == FIXED


def test_an_empty_declaration_on_a_subclass_keeps_the_fixed_floor() -> None:
    child = type("Child", (uidrive.Device,), {"_CHANGING_PREFIXES": ()})
    assert _class_floor(child) == FIXED


@pytest.mark.parametrize(
    "command", ["input tap 1 2", "monkey -p pkg 1", "am force-stop pkg"]
)
def test_a_marked_command_of_the_floor_still_counts_as_changing(command: str) -> None:
    device = _recording(uidrive.Device)()
    device._shell_text(command, read_only=True)
    device._shell(command, read_only=True)
    assert device.calls == [(True, True)] * 2


def test_a_marked_read_stays_a_read() -> None:
    # "input" alone prints the usage text: no space, not an input command.
    device = _recording(uidrive.Device)()
    device._shell_text("input", read_only=True)
    device._shell("dumpsys window displays", read_only=True)
    assert device.calls == [(False, False)] * 2


def _screens() -> tuple[Screen, ...]:
    field = El(
        (10, 100, 300, 160),
        hint="Search",
        rid=f"{SHOP}:id/query",
        cls="android.widget.EditText",
        focusable=True,
        focused=True,
    )
    return (
        Screen("main", f"{SHOP}/.Main", (field, El((10, 300, 300, 600), text="List"))),
    )


def _record_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[type, str, bool]]:
    """Record (sending class, command, read_only) of every shell request; the
    sending class is the nearest caller that is a method of a class of the
    device, `_PinMixin` itself left out."""
    owners: dict[object, type] = {}
    for klass in uidrive.Device.__mro__:
        for value in vars(klass).values():
            function = value.fget if isinstance(value, property) else value
            code = getattr(function, "__code__", None)
            if code is not None and klass is not _PinMixin:
                owners[code] = klass
    records: list[tuple[type, str, bool]] = []
    # `_shell` goes through `_shell_text`, so this sees both.
    original = _PinMixin._shell_text

    def recorded(self, command, **kwargs):
        frame = sys._getframe(1)
        owner = None
        while frame is not None and owner is None:
            owner = owners.get(frame.f_code)
            frame = frame.f_back
        assert owner is not None, command
        records.append((owner, command, kwargs.get("read_only", False)))
        return original(self, command, **kwargs)

    monkeypatch.setattr(_PinMixin, "_shell_text", recorded)
    return records


def _send_everything(device: uidrive.Device) -> None:
    """Every input method once, and the long press and the wheel turn."""
    device.dump()
    device.tap((50, 400))
    device.tap((50, 400), long=True)
    device.swipe((50, 500), (50, 300))
    device.scroll("down")
    device.scroll_display("down")
    device.key("BACK")
    device.type_text("abc")
    device._wheel_scroll((50, 400), 1)
    device.paste_text("x", package=SHOP)


def test_every_unmarked_request_starts_with_what_its_mixin_declares(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeAndroid(
        fake_adb, SERIAL, _screens(), start="main", transport_id=7,
        general_swipes=True, wheel=True, clipboard=True,
    )  # fmt: skip
    records = _record_requests(monkeypatch)
    _send_everything(uidrive.Device(adb_server=fake_adb.address))
    sending = {}
    for owner, command, read_only in records:
        if read_only:
            continue
        declared = vars(owner).get("_CHANGING_PREFIXES", ())
        assert command.startswith(declared), (owner.__name__, command)
        sending.setdefault(owner, []).append(command)
    # Both mixins sent something, and nothing else sent unmarked.
    assert set(sending) == set(DECLARED)
    # Tap, long press, swipe, two scrolls, key, text and wheel; the paste key.
    assert len(sending[_InputMixin]) == 8
    assert len(sending[_ClipboardMixin]) == 1
    # The same commands reached the device.
    received = [c for _, kind, c in fake_adb.commands if kind == "shell"]
    for commands in sending.values():
        assert set(commands) <= set(received)
