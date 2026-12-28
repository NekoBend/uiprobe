"""The fixed floor of the pin, with adbwire alone.

A shell request through `_shell` or `_shell_text` whose command starts with an
entry of the fixed floor of `adbwire.pin` (the three entries below, written
out), or with a prefix that a class of the device's MRO declares in
`_CHANGING_PREFIXES`, counts as changing even when the caller marks it
read-only. Both are checked at every request. (A request sent with `_call`
directly is classified by its caller alone.) The tests use a bare subclass of
`_PinMixin` and show that nothing can make the floor weaker than the fixed
one:

* the bare subclass, and `_PinMixin` itself, have exactly the three fixed
  entries, and the start of stateset's vibrate script is not among them;
* a subclass that declares ``()`` keeps what its bases declared; another base
  whose `__init_subclass__` skips ``super()``, a `_floor` in a class body or
  on the instance, and a declaration on the instance change nothing; no code
  in adbwire stores a floor, or assigns `_CHANGING_PREFIXES` outside the
  class body of `_PinMixin`;
* a malformed declaration (a descriptor included) fails when the class is
  made, and again at every request, marked or not, when the class was made
  without the check;
* the rule's table holds, and so do prefixes declared on top of the fixed
  floor (each of them, as they are when the request is made, also with
  ``strict``); a str subclass is classified and sent as a plain str.

The tools' own device classes and what their sending mixins declare are
checked by the tools' tests, with the parts in request_checks.py.
"""

from __future__ import annotations

import re
import types
from pathlib import Path
from typing import ClassVar

import pytest

import adbwire
from adbwire.pin import _FIXED_FLOOR, _class_floor, _PinMixin

from .request_checks import (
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

# The source of adbwire, and the folder its paths are named from.
ADBWIRE = Path(adbwire.__file__).parent

SERIAL = "emulator-5554"


class _BarePin(_PinMixin):
    """A pinned device with no mixin at all."""


# --- 1. the fixed floor holds ---


def test_the_fixed_floor_keeps_its_three_entries() -> None:
    assert _FIXED_FLOOR == ("input ", "monkey ", "am ")


def test_a_bare_pin_does_not_hold_the_vibrate_script() -> None:
    # The script belongs to stateset, which declares it in its own mixin.
    assert VIBRATE_SCRIPT_START not in _FIXED_FLOOR
    assert VIBRATE_SCRIPT_START not in _class_floor(_BarePin)
    assert VIBRATE_SCRIPT_START not in _class_floor(_PinMixin)
    device = _recording(_BarePin)()
    assert flags_of_marked(device, VIBRATE_SCRIPT_START + "x") == [(False, False)]


def test_a_bare_pin_has_the_fixed_floor() -> None:
    assert set(FIXED) <= set(_class_floor(_BarePin))
    assert _class_floor(_BarePin)[: len(FIXED)] == FIXED


def test_today_the_floor_of_a_bare_pin_is_the_fixed_one() -> None:
    assert _class_floor(_BarePin) == FIXED
    assert _class_floor(_PinMixin) == FIXED


def test_a_declared_prefix_is_added_to_the_fixed_floor() -> None:
    class Twice:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = ("cmd vibrator ", "input ")

    class WithExtra(_PinMixin, Twice):
        pass

    assert _class_floor(WithExtra) == (*FIXED, "cmd vibrator ")


# --- 2. nothing removes an entry ---


def test_an_empty_declaration_keeps_the_bases_and_the_fixed_floor() -> None:
    class Base(_PinMixin, _Extra):
        pass

    class Child(Base):
        _CHANGING_PREFIXES = ()

    class BareChild(_BarePin):
        _CHANGING_PREFIXES = ()

    assert _class_floor(Child) == (*FIXED, EXTRA)
    assert _class_floor(BareChild) == FIXED
    assert (
        flags_of_marked(_recording(Child)(), *FIXED_COMMANDS, EXTRA + "off")
        == [(True, True)] * 4
    )


def test_a_base_that_skips_the_class_hook_removes_nothing() -> None:
    custom = type("CustomDevice", (_OtherMixin, _BarePin), {})
    with_extra = type("CustomExtraDevice", (_OtherMixin, _BarePin, _Extra), {})
    assert flags_of_marked(_recording(custom)(), *FIXED_COMMANDS) == [(True, True)] * 3
    assert flags_of_marked(
        _recording(with_extra)(), *FIXED_COMMANDS, EXTRA + "off", "dumpsys window"
    ) == [(True, True)] * 4 + [(False, False)]


def test_a_floor_in_a_class_body_or_on_the_instance_does_not_matter() -> None:
    class Sneaky(_PinMixin):
        _floor = ()

    device = _recording(Sneaky)()
    vars(device)["_floor"] = ()
    vars(device)["_CHANGING_PREFIXES"] = ()
    assert flags_of_marked(device, *FIXED_COMMANDS) == [(True, True)] * 3
    extra = _recording(type("ExtraDevice", (_BarePin, _Extra), {}))()
    vars(extra)["_floor"] = ()
    vars(extra)["_CHANGING_PREFIXES"] = ()
    assert flags_of_marked(extra, EXTRA + "off") == [(True, True)]


def test_no_floor_is_stored() -> None:
    # The floor is worked out at every request, never kept.
    assert writes("_floor", ADBWIRE.rglob("*.py"), ADBWIRE.parent) == set()


def test_prefixes_are_declared_only_in_the_class_body_of_the_pin() -> None:
    found = writes("_CHANGING_PREFIXES", ADBWIRE.rglob("*.py"), ADBWIRE.parent)
    assert found == {("adbwire/pin.py", "_PinMixin")}


# --- 3. a malformed declaration fails ---


@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_when_the_class_is_made(
    prefixes: object, error: type[Exception]
) -> None:
    with pytest.raises(error, match="_CHANGING_PREFIXES"):
        type("Bad", (_PinMixin,), {"_CHANGING_PREFIXES": prefixes})
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
        type("BadDevice", (_BarePin, mixin), {})


@pytest.mark.parametrize("read_only", [True, False])
@pytest.mark.parametrize(("prefixes", "error"), MALFORMED)
def test_a_malformed_declaration_fails_at_the_request_too(
    prefixes: object, error: type[Exception], *, read_only: bool
) -> None:
    # The class hook did not run (another base skipped it): every request
    # checks, marked or not, through both entry points, and nothing is sent.
    mixin = type("BadMixin", (), {"_CHANGING_PREFIXES": prefixes})
    device = _recording(type("BadDevice", (_OtherMixin, _BarePin, mixin), {}))()
    for command in ("dumpsys window", "input tap 1 2"):
        with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
            device._shell_text(command, read_only=read_only)
        with pytest.raises(error, match=re.escape("BadMixin._CHANGING_PREFIXES")):
            device._shell(command, read_only=read_only)
    assert device.calls == []  # ty: ignore[missing-attribute]


# --- 4. the rule ---


@pytest.mark.parametrize(("command", "read_only", "changing"), RULE)
def test_the_rule_holds_on_a_bare_pin(
    command: str, *, read_only: bool, changing: bool
) -> None:
    device = _recording(_BarePin)()
    device._shell_text(command, read_only=read_only)
    assert device.calls == [{"strict": changing, "changing": changing}]  # ty: ignore[missing-attribute]


def test_a_declared_prefix_counts_as_changing_when_marked() -> None:
    device = _recording(type("ExtraDevice", (_BarePin, _Extra), {}))()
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

    device = _recording(type("TwoDevice", (_BarePin, Two, Third), {}))()
    commands = (EXTRA + "off", "cmd power reboot", "settings put a b", "cmd x")
    assert flags_of_marked(device, *commands) == [(True, True)] * 3 + [(False, False)]


def test_a_declaration_changed_between_requests_counts_at_once() -> None:
    # Nothing is kept from one request to the next.
    class Changing:
        _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = (EXTRA,)

    device = _recording(type("ChangingDevice", (_BarePin, Changing), {}))()
    assert flags_of_marked(device, EXTRA + "off", "cmd power reboot") == [
        (True, True),
        (False, False),
    ]
    Changing._CHANGING_PREFIXES = ("cmd power ",)
    assert flags_of_marked(device, EXTRA + "off", "cmd power reboot")[2:] == [
        (False, False),
        (True, True),
    ]


def test_a_strict_marked_request_keeps_the_floor() -> None:
    device = _recording(type("ExtraDevice", (_BarePin, _Extra), {}))()
    for command in (*FIXED_COMMANDS, EXTRA + "off", "dumpsys window"):
        device._shell_text(command, strict=True, read_only=True)
    calls = device.calls  # ty: ignore[missing-attribute]
    assert [(c["strict"], c["changing"]) for c in calls] == [(True, True)] * 4 + [
        (True, False)
    ]


def test_a_str_subclass_is_classified_and_sent_as_a_plain_str() -> None:
    sent: list[object] = []

    class Client:
        def shell(self, serial: str, command: object, **kwargs: object) -> bytes:
            del serial, kwargs
            sent.append(command)
            return b""

    class Sending(_BarePin, _Extra):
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
    for command in (*FIXED_COMMANDS, EXTRA + "off"):
        device._shell_text(_Odd(command), read_only=True)
        device._shell(_Odd(command), read_only=True)
    assert device.calls == [(True, True)] * 8
    assert [type(c) for c in sent] == [str] * 8
    assert sent == [c for c in (*FIXED_COMMANDS, EXTRA + "off") for _ in range(2)]
