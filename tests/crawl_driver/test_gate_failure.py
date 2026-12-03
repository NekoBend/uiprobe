"""A gate read that fails closes its transition as not sent, then the run ends
as it always did."""

from __future__ import annotations

import errno
import json

import pytest

from tests.crawl_driver.helpers import TRANSPORT, commands, lines, run
from uiprobe.crawl_tree import read_tree
from uiprobe.errors import AdbError, DeviceNotFoundError
from uiprobe.runlog import RunWriter

_INPUTS = ("am ", "input ")


def _starts(out) -> int:
    path = out / "transitions.jsonl"
    if not path.exists():
        return 0
    return sum(1 for r in lines(path) if "action" in r)


def _sent(fake_adb) -> list[str]:
    return [c for c in commands(fake_adb) if c.startswith(_INPUTS)]


def _fail_in_gate(monkeypatch, device, out, name, make):
    """Make the first `name` read of a gate after the first launch fail with
    `make()`; the returned dict says (``done``) that it did."""
    original = getattr(device, name)
    state: dict[str, object] = {"done": False}

    def wrapper(*args, **kwargs):
        # The start line of the action in the gate is on disk before its gate.
        if not state["done"] and _starts(out) >= 2:
            state["done"] = True
            raise make()
        return original(*args, **kwargs)

    monkeypatch.setattr(device, name, wrapper)
    return state


def _check_closed(out, reason):
    records = lines(out / "transitions.jsonl")
    starts = [r["action_id"] for r in records if "action" in r]
    ends = {r["action_id"]: r for r in records if "action" not in r}
    assert sorted(ends) == starts  # a matching end line for every start line
    last = ends[starts[-1]]
    assert last["not_sent"] is True
    assert last["reason"] == reason
    tree = read_tree(out)
    assert tree.warnings == []


def _moved_epoch(device):
    def make():
        device._epoch += 1  # what a failed pinned request does before it raises
        return AdbError("connection closed", details={"reason": "closed"})

    return make


@pytest.mark.parametrize(
    ("name", "make", "reason"),
    [
        ("focused_window", "epoch", "adb_error"),
        ("keyboard_shown", "timeout", "adb_error"),
        ("foreground", "adb", "adb_error"),
        ("dump", "reconnected", "device_reconnected"),
        ("foreground", "changed", "device_changed"),
    ],
)
def test_a_failed_gate_read_closes_the_transition_as_not_sent(
    tmp_path, device, android, fake_adb, clock, monkeypatch, name, make, reason
):
    out = tmp_path / "run"
    errors = {
        "epoch": _moved_epoch(device),
        "timeout": lambda: AdbError(
            "timed out", details={"reason": "timeout", "timeout_seconds": 10.0}
        ),
        "adb": lambda: AdbError("no adb", details={}),
        "reconnected": lambda: DeviceNotFoundError(
            "again", details={"reason": "device_reconnected"}
        ),
        "changed": lambda: DeviceNotFoundError(
            "other", details={"reason": "device_changed"}
        ),
    }
    state = _fail_in_gate(monkeypatch, device, out, name, errors[make])
    with pytest.raises((AdbError, DeviceNotFoundError)):
        run(device, clock, out)
    assert state["done"]
    assert not [c for c in _sent(fake_adb) if c.startswith("input ")]
    assert not android.inputs  # no tap or key was sent
    _check_closed(out, reason)
    assert (
        json.loads((out / "run.json").read_text(encoding="utf-8"))["stop_reason"]
        == "error"
    )


def test_a_device_that_changed_in_the_gate_closes_the_tap_and_sends_nothing_more(
    tmp_path, device, android, fake_adb, clock, monkeypatch
):
    original = device.check_pin
    out = tmp_path / "run"
    swapped = []

    def check_pin(*, emulator):
        # The second tap's gate (action 3): the server gives the pinned
        # number to another device just before the check.
        if not swapped and _starts(out) >= 3:
            swapped.append(True)
            fake_adb.devices[:] = [
                {"serial": "R58M1234", "state": "device", "transport_id": TRANSPORT}
            ]
        return original(emulator=emulator)

    monkeypatch.setattr(device, "check_pin", check_pin)
    with pytest.raises(DeviceNotFoundError) as info:
        run(device, clock, out)
    assert swapped
    assert info.value.details["reason"] == "device_changed"
    assert len(android.inputs) == 1  # only the tap before the change
    _check_closed(out, "device_changed")
    assert (
        json.loads((out / "run.json").read_text(encoding="utf-8"))["stop_reason"]
        == "error"
    )


def _stop_reason(out):
    path = out / "run.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))["stop_reason"]


def _no_duplicates(out):
    ids = [
        r["action_id"] for r in lines(out / "transitions.jsonl") if "action" not in r
    ]
    assert len(ids) == len(set(ids))


def test_an_interrupt_while_the_end_line_is_written_keeps_the_gate_error(
    tmp_path, device, fake_adb, clock, monkeypatch
):
    out = tmp_path / "run"
    _fail_in_gate(
        monkeypatch, device, out, "focused_window", lambda: AdbError("lost", details={})
    )

    original = RunWriter.write_transition_end

    def interrupted(self, action_id, *args, **kwargs):
        if kwargs.get("not_sent"):
            raise KeyboardInterrupt
        return original(self, action_id, *args, **kwargs)

    monkeypatch.setattr(RunWriter, "write_transition_end", interrupted)
    with pytest.raises(AdbError):  # as on main, not an `interrupted` result
        run(device, clock, out)
    assert _stop_reason(out) == "error"
    assert not [c for c in _sent(fake_adb) if c.startswith("input ")]


@pytest.mark.parametrize("how", ["surrogate", "efbig"])
def test_a_failing_end_write_does_not_replace_the_gate_error(
    tmp_path, device, clock, monkeypatch, how
):
    out = tmp_path / "run"
    reason = "bad\udcff" if how == "surrogate" else "device_changed"
    _fail_in_gate(
        monkeypatch,
        device,
        out,
        "focused_window",
        lambda: DeviceNotFoundError("x", details={"reason": reason}),
    )
    if how == "efbig":
        original = RunWriter.write_transition_end

        def full(self, action_id, *args, **kwargs):
            if kwargs.get("not_sent"):
                raise OSError(errno.EFBIG, "File too large")
            return original(self, action_id, *args, **kwargs)

        monkeypatch.setattr(RunWriter, "write_transition_end", full)
    with pytest.raises(DeviceNotFoundError) as info:
        run(device, clock, out)
    assert info.value.details["reason"] == reason
    if how == "surrogate":
        # The word is not a plain one: the error's code stands in for it.
        _check_closed(out, info.value.code)
        assert _stop_reason(out) == "error"
    _no_duplicates(out)


def test_a_system_exit_in_the_gate_closes_the_transition(
    tmp_path, device, fake_adb, clock, monkeypatch
):
    out = tmp_path / "run"
    _fail_in_gate(monkeypatch, device, out, "foreground", lambda: SystemExit(3))
    with pytest.raises(SystemExit):
        run(device, clock, out)
    records = lines(out / "transitions.jsonl")
    assert records[-1]["not_sent"] is True
    assert records[-1]["reason"] == "internal_error"
    assert not [c for c in _sent(fake_adb) if c.startswith("input ")]
    _no_duplicates(out)
