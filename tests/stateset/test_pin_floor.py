"""The floor of the pin on `stateset.Device`.

A shell request whose command starts with an entry of the fixed floor of
`adbwire.pin` (written out below), or with a prefix that a class of the device
declares in `_CHANGING_PREFIXES`, counts as changing even when the caller
marks it read-only. The app mixin declares ``am `` and ``monkey ``, the
vibrate mixin the start of its script, only in their class bodies, and every
request that a mixin sends unmarked starts with what that mixin declares, so a
new command that a mixin forgets to declare fails here. The clipboard helper
sends through `_call`, where it says itself that each request changes the
device. A prefix that another class of the device declares counts too,
whatever its other bases and the instance do, and a malformed declaration
fails.
"""

from __future__ import annotations

import ast
import inspect
import re
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pytest

import stateset
from adbwire.pin import _class_floor, _PinMixin
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin, _ClipState
from stateset.vibrate import _VibrateMixin
from tests.fake_device import El, FakeAndroid, Screen
from uiprobe.device import Device as _ReadDevice

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

STATESET_DIR = Path(stateset.__file__).parent

FIXED = ("input ", "monkey ", "am ")
# The start of the vibrate script, written out.
VIBRATE_SCRIPT_START = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)
DECLARED = {
    _AppsMixin: ("am ", "monkey "),
    _VibrateMixin: (VIBRATE_SCRIPT_START,),
}
STATE_FLOOR = (*FIXED, VIBRATE_SCRIPT_START)
# A command for each entry of the floor of a class with the vibrate mixin.
FLOOR_COMMANDS = (
    "input tap 1 2",
    "monkey -p pkg 1",
    "am force-stop pkg",
    VIBRATE_SCRIPT_START + "x",
)

# A prefix that neither the fixed floor nor stateset's mixins hold.
EXTRA = "svc power "
SERIAL = "emulator-5554"
SHOP = "com.example.shop"

# stateset's device, and a stand-in that has the clipboard helper as well.
_HelperDevice = type(
    "_HelperDevice",
    (_ReadDevice, _ClipboardSetMixin, _AppsMixin, _VibrateMixin),
    {},
)
DEVICE_CLASSES = (stateset.Device, _HelperDevice)


def _recording(cls: type) -> type:
    """`cls` with just enough to see how a shell request is classified."""

    def __init__(self) -> None:  # noqa: N807
        self.calls = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append((strict, changing))
        return b""

    return type("Recording", (cls,), {"__init__": __init__, "_call": _call})


def test_the_mixins_declare_what_they_send() -> None:
    for mixin, prefixes in DECLARED.items():
        assert vars(mixin)["_CHANGING_PREFIXES"] == prefixes, mixin.__name__
    # The clipboard helper sends through `_call` with `changing` given.
    assert "_CHANGING_PREFIXES" not in vars(_ClipboardSetMixin)
    declaring = {
        klass
        for cls in DEVICE_CLASSES
        for klass in cls.__mro__
        if "_CHANGING_PREFIXES" in vars(klass)
    }
    assert declaring == {_PinMixin, *DECLARED}


def _is_namespace(node: ast.expr) -> bool:
    """Whether `node` is ``x.__dict__`` or ``vars(x)``."""
    if isinstance(node, ast.Attribute):
        return node.attr == "__dict__"
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "vars"
    )


def _is_constant(node: ast.expr | None, value: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == value


def _has_key(node: ast.expr, name: str) -> bool:
    """Whether `node` is a literal dict with the key `name`."""
    return isinstance(node, ast.Dict) and any(_is_constant(k, name) for k in node.keys)


def _call_writes(node: ast.Call, name: str) -> bool:
    """Whether the call stores or deletes `name`: ``setattr``, ``delattr``,
    ``__setattr__``, ``__delattr__``, or ``update`` or ``setdefault`` of a
    namespace."""
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in {"setattr", "delattr"} and any(
            _is_constant(arg, name) for arg in node.args[1:2]
        )
    if not isinstance(function, ast.Attribute):
        return False
    if function.attr in {"__setattr__", "__delattr__"}:
        # ``object.__setattr__(x, name, v)`` or ``x.__setattr__(name, v)``.
        return any(_is_constant(arg, name) for arg in node.args[:2])
    return _is_namespace(function.value) and _update_writes(node, function.attr, name)


def _update_writes(node: ast.Call, method: str, name: str) -> bool:
    """Whether a call of `method` of a namespace dict stores `name`."""
    if method == "setdefault":
        return any(_is_constant(arg, name) for arg in node.args[:1])
    if method != "update":
        return False
    unpacked = [keyword.value for keyword in node.keywords if keyword.arg is None]
    return any(keyword.arg == name for keyword in node.keywords) or any(
        _has_key(arg, name) for arg in (*node.args, *unpacked)
    )


def _writes(node: ast.AST, name: str) -> bool:
    """Whether `node` itself stores or deletes `name`; a function of that name
    counts, since a cached property stores what it returns."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return node.name == name
    if isinstance(node, ast.Name | ast.Attribute):
        written = node.id if isinstance(node, ast.Name) else node.attr
        return written == name and isinstance(node.ctx, ast.Store | ast.Del)
    if isinstance(node, ast.Subscript):
        return isinstance(node.ctx, ast.Store | ast.Del) and _is_constant(
            node.slice, name
        )
    if isinstance(node, ast.AugAssign):  # ``x.__dict__ |= {name: v}``
        return _is_namespace(node.target) and _has_key(node.value, name)
    return isinstance(node, ast.Call) and _call_writes(node, name)


def writes(source: str, name: str) -> list[str]:
    """Return, for each place in `source` that writes `name`, the class or
    function that encloses it."""
    found: list[str] = []

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, ast.AnnAssign) and node.value is None:
            return  # a bare annotation stores nothing
        if _writes(node, name):
            found.append(scope)
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            scope = node.name
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), "<module>")
    return found


def written_in_the_package(name: str) -> set[tuple[str, str]]:
    files = sorted(STATESET_DIR.rglob("*.py"))
    assert len(files) > 8, files
    return {
        (path.relative_to(STATESET_DIR).as_posix(), scope)
        for path in files
        for scope in writes(path.read_text(encoding="utf-8"), name)
    }


def test_prefixes_are_declared_only_in_the_two_class_bodies() -> None:
    assert written_in_the_package("_CHANGING_PREFIXES") == {
        ("apps.py", "_AppsMixin"),
        ("vibrate.py", "_VibrateMixin"),
    }


def test_no_floor_is_stored() -> None:
    # The floor is worked out at every request, never kept.
    assert written_in_the_package("_floor") == set()


@pytest.mark.parametrize(
    ("source", "scopes"),
    [
        ("_floor = ()", ["<module>"]),
        ("class A:\n    _floor: tuple = ()", ["A"]),
        ("def f(self):\n    self._floor = ()", ["f"]),
        ("def f(self):\n    del self._floor", ["f"]),
        ("def f(self):\n    setattr(self, '_floor', ())", ["f"]),
        ("def f(self):\n    delattr(self, '_floor')", ["f"]),
        ("def f(self):\n    object.__setattr__(self, '_floor', ())", ["f"]),
        ("def f(self):\n    self.__setattr__('_floor', ())", ["f"]),
        ("def f(self):\n    vars(self)['_floor'] = ()", ["f"]),
        ("def f(self):\n    self.__dict__.update(_floor=())", ["f"]),
        ("def f(self):\n    vars(self).update(_floor=())", ["f"]),
        ("def f(self):\n    vars(self).update({'_floor': ()})", ["f"]),
        ("def f(self):\n    self.__dict__.update({'_floor': ()})", ["f"]),
        (
            "class A:\n    def f(self):\n        self._floor = ()\n_floor = 1",
            ["f", "<module>"],
        ),
        ("def f(self):\n    self.__dict__.setdefault('_floor', ())", ["f"]),
        ("def f(self):\n    vars(self).setdefault('_floor', ())", ["f"]),
        ("class A:\n    @cached_property\n    def _floor(self):\n        ...", ["A"]),
        ("def f(self):\n    self.__dict__ |= {'_floor': ()}", ["f"]),
        ("def f(self):\n    vars(self).update(**{'_floor': ()})", ["f"]),
        ("def f(self):\n    self.__dict__ |= {'other': '_floor'}", []),
        ("class A:\n    _floor: tuple[str, ...]", []),
        ("def f(self):\n    vars(self).setdefault('other', '_floor')", []),
        ("def f(self):\n    self._floor: tuple[str, ...]", []),
        ("def f(self):\n    return self._floor", []),
        ("def f(self):\n    return getattr(self, '_floor')", []),
        ("def f(self):\n    object.__setattr__(self, 'other', '_floor_')", []),
        ("def f(self):\n    vars(self).update(other=1)", []),
        ("def f(table):\n    table.update({'_floor': ()})", []),
    ],
)
def test_the_write_checker_finds_exactly_the_writes(
    source: str, scopes: list[str]
) -> None:
    assert writes(source, "_floor") == scopes


@pytest.mark.parametrize("cls", DEVICE_CLASSES, ids=lambda c: c.__name__)
def test_the_device_has_the_fixed_floor_and_the_vibrate_script(cls: type) -> None:
    assert _class_floor(cls) == STATE_FLOOR
    # Without stateset's mixins the script is an ordinary request.
    assert _class_floor(_ReadDevice) == FIXED


def test_an_empty_declaration_on_a_subclass_keeps_the_floor() -> None:
    child = type("Child", (stateset.Device,), {"_CHANGING_PREFIXES": ()})
    assert _class_floor(child) == STATE_FLOOR


@pytest.mark.parametrize("command", FLOOR_COMMANDS)
def test_a_marked_command_of_the_floor_still_counts_as_changing(command: str) -> None:
    device = _recording(stateset.Device)()
    device._shell_text(command, read_only=True)
    device._shell(command, read_only=True)
    assert device.calls == [(True, True)] * 2


def test_a_marked_read_stays_a_read() -> None:
    # "am" alone prints the usage text: no space, not an app command.
    device = _recording(stateset.Device)()
    device._shell_text("am", read_only=True)
    device._shell("dumpsys window displays", read_only=True)
    assert device.calls == [(False, False)] * 2


class _Extra:
    """A sending mixin that declares a prefix of its own."""

    _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = (EXTRA,)


class _OtherBase:
    """Another base whose class hook skips ``super()`` and which sets a floor."""

    _floor = ()

    def __init_subclass__(cls) -> None:
        pass


@pytest.mark.parametrize(
    "bases",
    [(stateset.Device, _Extra), (_OtherBase, stateset.Device, _Extra)],
    ids=["device", "hook-skipped"],
)
def test_a_declared_prefix_counts_on_the_device(bases: tuple[type, ...]) -> None:
    device = _recording(type("ExtraDevice", bases, {}))()
    changing = (EXTRA + "off", *FLOOR_COMMANDS)
    for command in changing:
        device._shell_text(command, read_only=True)
    assert device.calls == [(True, True)] * len(changing)
    device.calls.clear()
    for command in ("svc", "dumpsys window"):
        device._shell_text(command, read_only=True)
    assert device.calls == [(False, False)] * 2


def test_a_base_that_skips_the_class_hook_keeps_the_floor() -> None:
    device = _recording(type("PlainDevice", (_OtherBase, stateset.Device), {}))()
    for command in FLOOR_COMMANDS:
        device._shell_text(command, read_only=True)
    assert device.calls == [(True, True)] * len(FLOOR_COMMANDS)


# (command, marked read-only, counts as changing)
RULE = [
    ("dumpsys window", True, False),
    ("dumpsys window", False, True),  # unmarked: counts as changing
    ("rm -f /data/local/tmp/x", False, True),
    ("svc", False, True),
    ("input", False, True),
    ("input tap 1 2", True, True),  # the floor wins over the mark
    ("am force-stop pkg", True, True),
    ("monkey -p pkg 1", True, True),
    (VIBRATE_SCRIPT_START + "x", True, True),
    ("input", True, False),  # the usage text: no space, a read
    (EXTRA + "off", True, False),  # declared by no class of the device
]


@pytest.mark.parametrize(("command", "read_only", "changing"), RULE)
def test_the_rule_holds_on_the_device(
    command: str, *, read_only: bool, changing: bool
) -> None:
    device = _recording(stateset.Device)()
    device._shell_text(command, read_only=read_only)
    assert device.calls == [(changing, changing)]


def test_an_unmarked_request_counts_as_changing_by_default() -> None:
    device = _recording(stateset.Device)()
    device._shell_text("dumpsys window")
    device._shell("dumpsys window")
    assert device.calls == [(True, True)] * 2


def test_a_strict_marked_request_keeps_the_floor() -> None:
    # `strict` asks for a proven pin on a read too; it changes nothing else.
    device = _recording(type("ExtraDevice", (stateset.Device, _Extra), {}))()
    device._shell_text("dumpsys window", read_only=True, strict=True)
    assert device.calls == [(True, False)]
    device.calls.clear()
    changing = (*FLOOR_COMMANDS, EXTRA + "off")
    for command in changing:
        device._shell_text(command, read_only=True, strict=True)
    assert device.calls == [(True, True)] * len(changing)


def test_a_declaration_or_a_floor_on_the_instance_does_not_matter() -> None:
    declaring = _recording(type("ExtraDevice", (stateset.Device, _Extra), {}))()
    vars(declaring)["_floor"] = ()
    vars(declaring)["_CHANGING_PREFIXES"] = ()
    declaring._shell_text(EXTRA + "off", read_only=True)
    declaring._shell_text(VIBRATE_SCRIPT_START + "x", read_only=True)
    assert declaring.calls == [(True, True)] * 2
    plain = _recording(stateset.Device)()
    vars(plain)["_CHANGING_PREFIXES"] = (EXTRA,)
    plain._shell_text(EXTRA + "off", read_only=True)
    assert plain.calls == [(False, False)]


class _Text(str):
    __slots__ = ()


class _Tuple(tuple):
    __slots__ = ()


MALFORMED = [
    (("",), ValueError),
    (("input ", ""), ValueError),
    ((1,), TypeError),
    ((b"input ",), TypeError),
    ((None,), TypeError),
    ((_Text("input "),), TypeError),
    ("input ", TypeError),  # a str, not a tuple of them
    (["input "], TypeError),
    (_Tuple(("input ",)), TypeError),  # a tuple subclass
    (None, TypeError),
    (types.DynamicClassAttribute(lambda _: ()), TypeError),  # a descriptor
    (property(lambda _: ()), TypeError),
]


@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_when_a_device_class_is_made(
    prefixes: object, error: type[Exception]
) -> None:
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
        type("BadDevice", (stateset.Device, mixin), {})


@pytest.mark.parametrize("read_only", [True, False])
@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_at_the_request_too(
    prefixes: object, error: type[Exception], *, read_only: bool
) -> None:
    # The class hook did not run (another base skipped it): every request
    # checks, marked or not, through both entry points, and nothing is sent.
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    bases = (_OtherBase, stateset.Device, mixin)
    device = _recording(type("BadDevice", bases, {}))()
    for command in ("dumpsys window", "am force-stop pkg"):
        for send in (device._shell_text, device._shell):
            with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
                send(command, read_only=read_only)
    assert device.calls == []


class _Odd(str):
    """A command whose `startswith` answers no for every tuple."""

    __slots__ = ()

    def startswith(self, *args: object) -> bool:  # noqa: ARG002
        return False


def test_a_str_subclass_is_classified_and_sent_as_a_plain_str() -> None:
    sent: list[object] = []

    class Client:
        def shell(self, serial: str, command: object, **kwargs: object) -> bytes:
            del serial, kwargs
            sent.append(command)
            return b""

    class Sending(stateset.Device, _Extra):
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
    commands = (*FLOOR_COMMANDS, EXTRA + "off")
    for command in commands:
        device._shell_text(_Odd(command), read_only=True)
        device._shell(_Odd(command), read_only=True)
    assert device.calls == [(True, True)] * (2 * len(commands))
    assert [type(c) for c in sent] == [str] * (2 * len(commands))
    assert sent == [c for c in commands for _ in range(2)]


def _screens() -> tuple[Screen, ...]:
    return (
        Screen("main", f"{SHOP}/.Main", (El((10, 300, 300, 600), text="List"),)),
        Screen("launcher", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
    )


def _fake(fake_adb: FakeAdbServer) -> None:
    FakeAndroid(
        fake_adb, SERIAL, _screens(), start="main", transport_id=7,
        clipboard=True, vibrator=True,
    )  # fmt: skip


def _record_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[type, str, bool]]:
    """Record (sending class, command, read_only) of every request that goes
    through `_shell` or `_shell_text`; the sending class is the nearest caller
    that is a method of a class of the device, `_PinMixin` itself left out."""
    owners: dict[object, type] = {}
    for klass in stateset.Device.__mro__:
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


def test_every_unmarked_request_starts_with_what_its_mixin_declares(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake(fake_adb)
    records = _record_requests(monkeypatch)
    device = stateset.Device(adb_server=fake_adb.address)
    device.launch(SHOP, restart=True)
    device.stop_app(SHOP)
    device.vibrate(100)
    device.launch(SHOP)
    sending: dict[type, list[str]] = {}
    for owner, command, read_only in records:
        if read_only:
            continue
        declared = vars(owner).get("_CHANGING_PREFIXES", ())
        assert command.startswith(declared), (owner.__name__, command)
        sending.setdefault(owner, []).append(command)
    # Both mixins sent something, and nothing else sent unmarked.
    assert set(sending) == set(DECLARED)
    # Stop and start, stop, start; one vibrate script.
    assert len(sending[_AppsMixin]) == 4
    assert len(sending[_VibrateMixin]) == 1
    # Every one of them reached the device.
    received = [command for _, kind, command in fake_adb.commands if kind == "shell"]
    for commands in sending.values():
        for command in commands:
            assert command in received


def test_every_request_of_the_clipboard_helper_counts_as_changing(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake(fake_adb)
    mine = {
        value.__func__.__code__ if isinstance(value, staticmethod) else value.__code__
        for value in vars(_ClipboardSetMixin).values()
        if inspect.isfunction(value) or isinstance(value, staticmethod)
    }
    records: list[tuple[str, bool]] = []
    original = _PinMixin._call

    def recorded(self, send, **kwargs):
        caller = sys._getframe(1).f_code
        if caller in mine:
            records.append((caller.co_name, kwargs["changing"]))
        return original(self, send, **kwargs)

    device = _HelperDevice(adb_server=fake_adb.address)
    device.pin_transport()
    monkeypatch.setattr(_PinMixin, "_call", recorded)
    state = _ClipState(deadline=device._clock() + 60)
    stream = device._start_helper(device._helper_jar(), state)
    device._set_clip(stream, "x", state)
    device._clear_clip(stream, state)
    device._release(state)
    assert device._remove_helper()
    assert records == [
        ("_start_helper", True),  # the push
        ("_start_helper", True),  # the start of the helper
        ("_cleanup_shell", True),
    ]
