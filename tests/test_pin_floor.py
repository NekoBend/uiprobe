"""The floor of the pin: which commands count as changing even when marked.

A request through `_shell_text` whose command starts with an entry of the
class's floor counts as changing even when the caller marks it read-only. The
floor of every class of `_PinMixin` is the fixed floor of `adbwire.pin` (the
four entries below, written out) plus the `_CHANGING_PREFIXES` that the
classes of its MRO declare in their own bodies. The tests show that nothing
can make the floor weaker than the fixed one:

* every Device class, and a bare subclass of `_PinMixin`, has the four fixed
  entries, and the classes as they are now have exactly those four;
* a subclass that declares ``()`` keeps what its bases declared, and no code
  in src writes `_floor`, or `_CHANGING_PREFIXES` outside a class body;
* a malformed declaration fails when the class is made;
* the rule's table holds on every Device class;
* every request that a sending mixin sends unmarked, in one run of every send
  method on a fake device, starts with a prefix that this mixin declares
  itself (the fixed floor does not count), so a new command that a mixin
  forgets to declare fails here.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

import uiprobe
from adbwire.pin import _PinMixin
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin
from stateset.vibrate import _VibrateMixin
from tests.fake_device import El, FakeAndroid, Screen
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uiprobe.device import Device
from uiprobe.device.readdevice import _ReadDevice

if TYPE_CHECKING:
    from tests.fake_adb_server import FakeAdbServer

SRC = Path(uiprobe.__file__).parent.parent

# The fixed floor, written out: it holds for every class, whatever it declares.
FIXED = (
    "input ",
    "monkey ",
    "am ",
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in ',
)


class _BarePin(_PinMixin):
    """A pinned device with no mixin at all."""


# Stand-ins for the Device classes of each tool (the input side, stateset, and
# the crawler that holds both), made from today's mixins.
_InputDevice = type("_InputDevice", (_ReadDevice, _InputMixin, _ClipboardMixin), {})
_StateSetDevice = type(
    "_StateSetDevice", (_ReadDevice, _ClipboardSetMixin, _AppsMixin, _VibrateMixin), {}
)
_CrawlDevice = type("_CrawlDevice", (_InputDevice, _StateSetDevice), {})

DEVICE_CLASSES = (
    _ReadDevice,
    Device,
    _InputDevice,
    _StateSetDevice,
    _CrawlDevice,
    _BarePin,
)

# The mixins that send a command which changes the device through
# `_shell_text`, with what each declares.
DECLARED = {
    _InputMixin: ("input ",),
    _ClipboardMixin: ("input ",),
    _AppsMixin: ("am ", "monkey "),
    _VibrateMixin: (FIXED[3],),
}


def declared(cls: type) -> set[str]:
    """What the classes of `cls`'s MRO declare, without the fixed floor."""
    return {
        prefix
        for klass in cls.__mro__
        for prefix in vars(klass).get("_CHANGING_PREFIXES", ())
    }


# --- 1. the fixed floor holds for every class ---


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_every_device_class_has_the_fixed_floor(cls: type[_PinMixin]) -> None:
    assert set(FIXED) <= set(cls._floor)
    assert cls._floor[: len(FIXED)] == FIXED


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_today_the_floor_of_every_class_is_the_fixed_one(cls: type[_PinMixin]) -> None:
    # What the mixins declare overlaps the fixed floor: nothing changed.
    assert cls._floor == FIXED
    assert _PinMixin._floor == FIXED


def test_the_mixins_declare_what_they_send() -> None:
    for mixin, prefixes in DECLARED.items():
        assert vars(mixin)["_CHANGING_PREFIXES"] == prefixes, mixin.__name__
    # stateset's clipboard sends through `_call` with `changing` given.
    assert "_CHANGING_PREFIXES" not in vars(_ClipboardSetMixin)
    declaring = {
        klass
        for cls in DEVICE_CLASSES
        for klass in cls.__mro__
        if "_CHANGING_PREFIXES" in vars(klass)
    }
    assert declaring == {_PinMixin, *DECLARED}


def test_a_declared_prefix_is_added_to_the_fixed_floor() -> None:
    class Extra:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = ("cmd vibrator ", "input ")

    class WithExtra(_PinMixin, Extra):
        pass

    assert WithExtra._floor == (*FIXED, "cmd vibrator ")


# --- 2. nothing removes an entry ---


def test_an_empty_declaration_keeps_the_bases_and_the_fixed_floor() -> None:
    class Extra:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = ("svc power ",)

    class Base(_PinMixin, Extra):
        pass

    class Child(Base):
        _CHANGING_PREFIXES = ()

    class DeviceChild(Device):
        _CHANGING_PREFIXES = ()

    assert Child._floor == (*FIXED, "svc power ")
    assert DeviceChild._floor == FIXED


def test_a_floor_written_in_a_class_body_is_replaced() -> None:
    class Sneaky(_PinMixin):
        _floor = ()

    assert Sneaky._floor == FIXED


def _writes(name: str) -> set[tuple[str, str]]:
    """Every place in src that assigns or deletes `name` (as an attribute, a
    name or through setattr/delattr), as (file, enclosing class or function)."""
    found: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        file = path.relative_to(SRC).as_posix()
        for scope in ast.walk(tree):
            if not isinstance(scope, ast.Module | ast.ClassDef | ast.FunctionDef):
                continue
            where = getattr(scope, "name", "<module>")
            for node in ast.iter_child_nodes(scope):
                for inner in _same_scope(node):
                    if _writes_name(inner, name):
                        found.add((file, where))
    return found


def _same_scope(node: ast.AST) -> list[ast.AST]:
    """`node` and what it holds, down to (not into) a nested class or function."""
    if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        return []
    nodes = [node]
    for child in ast.iter_child_nodes(node):
        nodes.extend(_same_scope(child))
    return nodes


def _writes_name(node: ast.AST, name: str) -> bool:
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, ast.AugAssign | ast.AnnAssign) and (
        not isinstance(node, ast.AnnAssign) or node.value is not None
    ):
        targets = [node.target]
    elif isinstance(node, ast.Delete):
        targets = list(node.targets)
    elif isinstance(node, ast.NamedExpr):
        targets = [node.target]
    if any(
        (isinstance(t, ast.Attribute) and t.attr == name)
        or (isinstance(t, ast.Name) and t.id == name)
        for target in targets
        for t in ast.walk(target)
    ):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"setattr", "delattr"}
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == name
    )


def test_only_the_pin_writes_the_floor() -> None:
    assert _writes("_floor") == {
        ("adbwire/pin.py", "_PinMixin"),
        ("adbwire/pin.py", "__init_subclass__"),
    }


def test_prefixes_are_declared_only_in_class_bodies() -> None:
    # A later assignment would not reach `_floor`, which is made with the class.
    assert _writes("_CHANGING_PREFIXES") == {
        ("adbwire/pin.py", "_PinMixin"),
        ("uidrive/input.py", "_InputMixin"),
        ("uidrive/clipboard.py", "_ClipboardMixin"),
        ("stateset/apps.py", "_AppsMixin"),
        ("stateset/vibrate.py", "_VibrateMixin"),
    }


# --- 3. a malformed declaration fails when the class is made ---


class _Text(str):
    __slots__ = ()


@pytest.mark.parametrize(
    ("prefixes", "error"),
    [
        (("",), ValueError),
        (("input ", ""), ValueError),
        ((1,), TypeError),
        ((b"input ",), TypeError),
        ((None,), TypeError),
        ((_Text("input "),), TypeError),
        ("input ", TypeError),  # a str, not a tuple of them
        (["input "], TypeError),
        (None, TypeError),
    ],
)
def test_a_malformed_declaration_fails_when_the_class_is_made(
    prefixes: object, error: type[Exception]
) -> None:
    with pytest.raises(error, match="_CHANGING_PREFIXES"):
        type("Bad", (_PinMixin,), {"_CHANGING_PREFIXES": prefixes})
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
        type("BadDevice", (Device, mixin), {})


# --- 4. the rule on every class ---


def _recording(cls: type[_PinMixin]) -> type[_PinMixin]:
    """`cls` with just enough to see how `_shell_text` calls `_call`."""

    def __init__(self) -> None:  # noqa: N807
        self.calls = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append({"strict": strict, "changing": changing})
        return b""

    return type(
        f"Recording{cls.__name__}", (cls,), {"__init__": __init__, "_call": _call}
    )


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
@pytest.mark.parametrize(
    ("command", "read_only", "changing"),
    [
        ("dumpsys window", True, False),
        ("dumpsys window", False, True),  # unmarked: counts as changing
        ("rm -f /data/local/tmp/x", False, True),
        ("input tap 1 2", True, True),  # the floor wins over the mark
        ("am force-stop pkg", True, True),
        ("monkey -p pkg 1", True, True),
        (FIXED[3] + "x", True, True),  # the vibrate script
        ("input", True, False),  # the usage text: no space, a read
    ],
)
def test_the_rule_holds_on_every_class(
    cls: type[_PinMixin], command: str, *, read_only: bool, changing: bool
) -> None:
    device = _recording(cls)()
    device._shell_text(command, read_only=read_only)
    assert device.calls == [{"strict": changing, "changing": changing}]  # ty: ignore[missing-attribute]


# --- 5. every mixin declares what it sends ---

SERIAL = "emulator-5554"
SHOP = "com.example.shop"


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
        Screen("launcher", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
    )


def _owners(cls: type) -> dict[object, type]:
    """The code object of every method of `cls`'s MRO, with its class."""
    owners: dict[object, type] = {}
    for klass in cls.__mro__:
        for value in vars(klass).values():
            function = value.fget if isinstance(value, property) else value
            code = getattr(function, "__code__", None)
            if code is not None:
                owners[code] = klass
    return owners


def _record_requests(
    monkeypatch: pytest.MonkeyPatch, cls: type
) -> list[tuple[type, str, bool]]:
    """Record (sending class, command, read_only) of every `_shell_text`
    request; the sending class is the nearest caller that is a method of a
    class of `cls`'s MRO, `_PinMixin` itself left out."""
    owners = _owners(cls)
    records: list[tuple[type, str, bool]] = []
    original = _PinMixin._shell_text

    def recorded(self, command, **kwargs):
        frame = sys._getframe(1)
        owner = None
        while frame is not None and owner is None:
            klass = owners.get(frame.f_code)
            if klass is not None and klass is not _PinMixin:
                owner = klass
            frame = frame.f_back
        assert owner is not None, command
        records.append((owner, command, kwargs.get("read_only", False)))
        return original(self, command, **kwargs)

    monkeypatch.setattr(_PinMixin, "_shell_text", recorded)
    return records


def _send_everything(device: Device) -> None:
    """Every send method once, and the long press and the wheel turn."""
    device.dump()
    device.tap((50, 400))
    device.tap((50, 400), long=True)
    device.swipe((50, 500), (50, 300))
    device.scroll("down")
    device.scroll_display("down")
    device.key("BACK")
    device.type_text("abc")
    device._wheel_scroll((50, 400), 1)
    device.launch(SHOP, restart=True)
    device.stop_app(SHOP)
    device.vibrate(100)
    device.launch(SHOP)
    device.paste_text("x", package=SHOP)


def test_every_unmarked_request_starts_with_what_its_mixin_declares(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeAndroid(
        fake_adb, SERIAL, _screens(), start="main", transport_id=7,
        general_swipes=True, wheel=True, clipboard=True, vibrator=True,
    )  # fmt: skip
    records = _record_requests(monkeypatch, Device)
    _send_everything(Device(adb_server=fake_adb.address))
    sending = {}
    for owner, command, read_only in records:
        if read_only:
            continue
        assert command.startswith(tuple(declared(owner))), (owner.__name__, command)
        sending.setdefault(owner, set()).add(command.split()[0])
    # Every declaring mixin sent something, and nothing else sent unmarked.
    assert set(sending) == set(DECLARED)
    assert sending[_AppsMixin] == {"am"}
    assert sending[_InputMixin] == sending[_ClipboardMixin] == {"input"}
    # The same commands reached the device, and each is in the floor.
    changing = [c for _, kind, c in fake_adb.commands if kind == "shell"]
    for _, command, read_only in records:
        if not read_only:
            assert command in changing
            assert command.startswith(Device._floor)
