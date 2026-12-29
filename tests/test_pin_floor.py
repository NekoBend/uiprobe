"""The floor of the pin on the tools' device classes.

A shell request through `_shell` or `_shell_text` whose command starts with an
entry of the fixed floor of `adbwire.pin` (the three entries below, written
out), or with a prefix that a class of the device's MRO declares in
`_CHANGING_PREFIXES`, counts as changing even when the caller marks it
read-only. Both are checked at every request. (A request sent with `_call`
directly is classified by its caller alone.) The rule itself is checked with
a bare subclass of `_PinMixin` in adbwire's own tests; both use the
parts in tests/adbwire/request_checks.py. These tests show that nothing can make
the floor of a tool's device weaker than the fixed one:

* every Device class has the three fixed entries, and the classes as they are
  now have exactly those three, plus the start of the vibrate script on a
  class with stateset's vibrate mixin, which declares it (and only there,
  even when the request is marked read-only);
* a Device subclass that declares ``()`` keeps the fixed floor; another base
  whose `__init_subclass__` skips ``super()``, a `_floor` on the instance, and
  a declaration on the instance change nothing; no code in the tools' source
  stores a floor, or assigns `_CHANGING_PREFIXES` outside a class body;
* a malformed declaration of a mixin (a descriptor included) fails when a
  Device class is made, and again at every request, marked or not, when the
  class was made without the check;
* the rule's table holds on every Device class, and so do prefixes declared
  on top of the fixed floor (each of them, as they are when the request is
  made, also with ``strict``); a str subclass is classified and sent as a
  plain str;
* every request that a sending mixin sends unmarked, in one run of every send
  method on a fake device, starts with a prefix that this mixin declares
  itself (the fixed floor does not count), so a new command that a mixin
  forgets to declare fails here.
"""

from __future__ import annotations

import re
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

import stateset
import uidrive
import uiprobe
from adbwire.pin import _class_floor, _PinMixin
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin
from stateset.vibrate import _VibrateMixin
from tests.adbwire.request_checks import (
    EXTRA,
    FIXED,
    FIXED_COMMANDS,
    MALFORMED,
    RULE,
    VIBRATE_SCRIPT_START,
    _Extra,
    _Odd,
    _OtherMixin,
    _recording,
    flags_of_marked,
    writes,
)
from tests.fake_device import El, FakeAndroid, Screen
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uiprobe.device import Device as _ReadDevice

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SRC = Path(uiprobe.__file__).parent.parent


class Device(uidrive.Device, stateset.Device):
    """One class with everything uidrive and stateset send, as a tool built on
    both makes it."""


# The Device classes of each tool: uiprobe's read-only `Device`, uidrive's and
# stateset's, one that holds both (`Device` here), and stand-ins made from the
# mixins (stateset's with the clipboard mixin too). A bare subclass of
# `_PinMixin` is checked in adbwire's own tests.
_InputDevice = type("_InputDevice", (_ReadDevice, _InputMixin, _ClipboardMixin), {})
_StateSetDevice = type(
    "_StateSetDevice", (_ReadDevice, _ClipboardSetMixin, _AppsMixin, _VibrateMixin), {}
)
_BothDevice = type("_BothDevice", (_InputDevice, _StateSetDevice), {})

DEVICE_CLASSES = (
    _ReadDevice,
    uidrive.Device,
    stateset.Device,
    Device,
    _InputDevice,
    _StateSetDevice,
    _BothDevice,
)

# The mixins that send a command which changes the device through
# `_shell_text`, with what each declares.
DECLARED = {
    _InputMixin: ("input ",),
    _ClipboardMixin: ("input ",),
    _AppsMixin: ("am ", "monkey "),
    _VibrateMixin: (VIBRATE_SCRIPT_START,),
}


def expected_floor(cls: type) -> tuple[str, ...]:
    """The floor of `cls` today: the fixed one, and the start of the vibrate
    script when stateset's vibrate mixin is in the class."""
    if issubclass(cls, _VibrateMixin):
        return (*FIXED, VIBRATE_SCRIPT_START)
    return FIXED


def floor_commands(cls: type) -> tuple[str, ...]:
    """A command for each entry of `expected_floor(cls)`."""
    if issubclass(cls, _VibrateMixin):
        return (*FIXED_COMMANDS, VIBRATE_SCRIPT_START + "x")
    return FIXED_COMMANDS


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
    assert set(FIXED) <= set(_class_floor(cls))
    assert _class_floor(cls)[: len(FIXED)] == FIXED


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_today_the_floor_of_every_class_is_known(cls: type[_PinMixin]) -> None:
    # What the mixins declare overlaps the fixed floor, but for the vibrate
    # script, which only stateset's vibrate mixin declares.
    assert _class_floor(cls) == expected_floor(cls)
    assert _class_floor(_PinMixin) == FIXED


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_the_vibrate_script_counts_where_statesets_mixin_is(
    cls: type[_PinMixin],
) -> None:
    # Marked read-only or not, the script changes the device on a class with
    # stateset's vibrate mixin; elsewhere it is an ordinary request.
    with_mixin = issubclass(cls, _VibrateMixin)
    device = _recording(cls)()
    assert flags_of_marked(device, VIBRATE_SCRIPT_START + "x") == [
        (with_mixin, with_mixin)
    ]
    device = _recording(cls)()
    device._shell_text(VIBRATE_SCRIPT_START + "x")
    assert device.calls == [{"strict": True, "changing": True}]  # ty: ignore[missing-attribute]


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


# --- 2. nothing removes an entry ---


def test_an_empty_declaration_on_a_device_keeps_the_fixed_floor() -> None:
    class DeviceChild(Device):
        _CHANGING_PREFIXES = ()

    assert _class_floor(DeviceChild) == (*FIXED, VIBRATE_SCRIPT_START)


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_a_base_that_skips_the_class_hook_removes_nothing(
    cls: type[_PinMixin],
) -> None:
    custom = type("CustomDevice", (_OtherMixin, cls), {})
    with_extra = type("CustomExtraDevice", (_OtherMixin, cls, _Extra), {})
    commands = floor_commands(cls)
    assert flags_of_marked(_recording(custom)(), *commands) == [(True, True)] * len(
        commands
    )
    assert flags_of_marked(
        _recording(with_extra)(), *commands, EXTRA + "off", "dumpsys window"
    ) == [(True, True)] * (len(commands) + 1) + [(False, False)]


def test_a_floor_or_a_declaration_on_a_device_instance_does_not_matter() -> None:
    extra = _recording(type("ExtraDevice", (Device, _Extra), {}))()
    vars(extra)["_floor"] = ()
    vars(extra)["_CHANGING_PREFIXES"] = ()
    assert (
        flags_of_marked(extra, EXTRA + "off", VIBRATE_SCRIPT_START + "x")
        == [(True, True)] * 2
    )


def _tools_source() -> list[Path]:
    """Every source file of the four packages here. adbguest and adbwire can lie
    beside them, when they are installed."""
    files: list[Path] = []
    for package in ("stateset", "uicrawl", "uidrive", "uiprobe"):
        found = list((SRC / package).rglob("*.py"))
        assert found, package
        files += found
    return files


def test_no_floor_is_stored() -> None:
    # The floor is worked out at every request, never kept.
    assert writes("_floor", _tools_source(), SRC) == set()


def test_prefixes_are_declared_only_in_class_bodies() -> None:
    assert writes("_CHANGING_PREFIXES", _tools_source(), SRC) == {
        ("uidrive/input.py", "_InputMixin"),
        ("uidrive/clipboard.py", "_ClipboardMixin"),
        ("stateset/apps.py", "_AppsMixin"),
        ("stateset/vibrate.py", "_VibrateMixin"),
    }


# --- 3. a malformed declaration fails ---


@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_when_a_device_class_is_made(
    prefixes: object, error: type[Exception]
) -> None:
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
        type("BadDevice", (Device, mixin), {})


@pytest.mark.parametrize("read_only", [True, False])
@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_at_the_request_too(
    prefixes: object, error: type[Exception], *, read_only: bool
) -> None:
    # The class hook did not run (another base skipped it): every request
    # checks, marked or not, through both entry points, and nothing is sent.
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    device = _recording(type("BadDevice", (_OtherMixin, Device, mixin), {}))()
    for command in ("dumpsys window", "input tap 1 2"):
        with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
            device._shell_text(command, read_only=read_only)
        with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
            device._shell(command, read_only=read_only)
    assert device.calls == []  # ty: ignore[missing-attribute]


# --- 4. the rule on every class ---


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
@pytest.mark.parametrize(("command", "read_only", "changing"), RULE)
def test_the_rule_holds_on_every_class(
    cls: type[_PinMixin], command: str, *, read_only: bool, changing: bool
) -> None:
    # stateset's vibrate mixin adds the script to the floor of its classes.
    if command.startswith(VIBRATE_SCRIPT_START) and issubclass(cls, _VibrateMixin):
        changing = True
    device = _recording(cls)()
    device._shell_text(command, read_only=read_only)
    assert device.calls == [{"strict": changing, "changing": changing}]  # ty: ignore[missing-attribute]


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_a_declared_prefix_counts_as_changing_when_marked(cls: type[_PinMixin]) -> None:
    device = _recording(type("ExtraDevice", (cls, _Extra), {}))()
    assert flags_of_marked(device, EXTRA + "off", "svc", "dumpsys window") == [
        (True, True),
        (False, False),
        (False, False),
    ]


def test_every_declared_prefix_counts() -> None:
    class Two:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = (EXTRA, "cmd power ")

    class Third:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = ("settings put ",)

    device = _recording(type("TwoDevice", (Device, Two, Third), {}))()
    commands = (EXTRA + "off", "cmd power reboot", "settings put a b", "cmd x")
    assert flags_of_marked(device, *commands) == [(True, True)] * 3 + [(False, False)]


def test_a_declaration_changed_between_requests_counts_at_once() -> None:
    # Nothing is kept from one request to the next.
    class Changing:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = (EXTRA,)

    device = _recording(type("ChangingDevice", (Device, Changing), {}))()
    assert flags_of_marked(device, EXTRA + "off", "cmd power reboot") == [
        (True, True),
        (False, False),
    ]
    Changing._CHANGING_PREFIXES = ("cmd power ",)
    assert flags_of_marked(device, EXTRA + "off", "cmd power reboot")[2:] == [
        (False, False),
        (True, True),
    ]


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_a_strict_marked_request_keeps_the_floor(cls: type[_PinMixin]) -> None:
    device = _recording(type("ExtraDevice", (cls, _Extra), {}))()
    commands = floor_commands(cls)
    for command in (*commands, EXTRA + "off", "dumpsys window"):
        device._shell_text(command, strict=True, read_only=True)
    calls = device.calls  # ty: ignore[missing-attribute]
    assert [(c["strict"], c["changing"]) for c in calls] == [(True, True)] * (
        len(commands) + 1
    ) + [(True, False)]


def test_a_str_subclass_is_classified_and_sent_as_a_plain_str() -> None:
    sent: list[object] = []

    class Client:
        def shell(self, serial: str, command: object, **kwargs: object) -> bytes:
            del serial, kwargs
            sent.append(command)
            return b""

    class Sending(Device, _Extra):
        def __init__(self) -> None:
            self.calls = []
            self._client = Client()
            self._info = types.SimpleNamespace(serial=SERIAL)
            self._launch_holds = 0

        def _call(self, send, *, strict, changing, dispatch=None):
            del dispatch
            self.calls.append((strict, changing))
            return send({}, None) if changing else send({})

    device = Sending()
    commands = (*floor_commands(Sending), EXTRA + "off")
    for command in commands:
        device._shell_text(_Odd(command), read_only=True)
        device._shell(_Odd(command), read_only=True)
    assert device.calls == [(True, True)] * (2 * len(commands))
    assert [type(c) for c in sent] == [str] * (2 * len(commands))
    assert sent == [c for c in commands for _ in range(2)]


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
            assert command.startswith(_class_floor(Device))
