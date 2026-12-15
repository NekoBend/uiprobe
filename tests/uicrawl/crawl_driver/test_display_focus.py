"""A crawl on a device with two displays.

On a foldable the crawl's tap window check is needed: a crawl with the check
off refuses to press while more than one display has been seen, with the cause
``several_displays_need_tap_window_check`` (a relaunch is still sent, a BACK
after it is not), the displays seen in the observation stay seen in the gate,
the last check is uiprobe's own function and not caller code, and a new run
starts without the displays seen. The shapes follow a foldable at API 37; the
values are made up.
"""

from __future__ import annotations

import inspect
import sys

import pytest

from tests.fake_device import FakeAndroid
from uicrawl import Device, crawl_driver
from uicrawl.crawl import Back, Limits, Relaunch, Tap
from uicrawl.guards import Policy
from uiprobe.device.focus import displays_seen

from .helpers import SCREENS, TRANSPORT, Clock, _gate_run, lines, run

SERIAL = "emulator-5554"

# --- a crawl on two displays ---

# Added to the fake's `dumpsys window`: a second display without focus.
SECOND_DISPLAY = (
    "  Display: mDisplayId=0 (organized)\n"
    "  Display: mDisplayId=1 (organized)\n"
    "  mCurrentFocus=null\n"
    "  mTopFocusedDisplayId=0\n"
)


@pytest.mark.parametrize("check", [True, False], ids=["checked", "unchecked"])
def test_a_crawl_on_two_displays_needs_the_tap_window_check(tmp_path, fake_adb, check):
    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, api=36
    )
    android.extra_dumpsys["window"] = SECOND_DISPLAY
    device = Device(adb_server=fake_adb.address, pin=True)
    out = tmp_path / "run"
    run(
        device,
        Clock(),
        out,
        limits=Limits(actions=4),
        policy=Policy(check_tap_window=check),
    )
    records = lines(out / "transitions.jsonl")
    refused = [r for r in records if r.get("reason") == "focus_unknown"]
    if check:
        assert [i for i in android.inputs if i.kind == "tap"]
        assert not refused
    else:
        assert android.inputs == []
        assert refused
        assert refused[0]["details"] == {
            "cause": "several_displays_need_tap_window_check"
        }


def gate_run(tmp_path, fake_adb, extra: str):
    """A crawl run with the tap window check off, after its launch and first
    observation; `extra` is added to the fake's `dumpsys window`."""

    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, api=36
    )
    android.extra_dumpsys["window"] = extra
    device = Device(adb_server=fake_adb.address, pin=True)
    driver, engine, observation = _gate_run(
        tmp_path, device, Clock(), policy=Policy(check_tap_window=False)
    )
    return android, device, driver, engine, observation


def last_end(tmp_path) -> dict:
    return lines(tmp_path / "run" / "transitions.jsonl")[-1]


def last_start(tmp_path) -> dict:
    starts = [r for r in lines(tmp_path / "run" / "transitions.jsonl") if "action" in r]
    return starts[-1]


CAUSE = {"cause": "several_displays_need_tap_window_check"}


@pytest.mark.parametrize("kind", ["tap", "back"])
def test_the_gate_refuses_unchecked_input_on_two_displays(tmp_path, fake_adb, kind):
    android, _, driver, engine, observation = gate_run(
        tmp_path, fake_adb, SECOND_DISPLAY
    )
    action = engine.next(observation) if kind == "tap" else Back()
    assert isinstance(action, Tap | Back)
    driver.send(action, observation)
    assert android.inputs == []
    assert last_start(tmp_path)["action"]["kind"] == kind
    end = last_end(tmp_path)
    assert (end["reason"], end["details"]) == ("focus_unknown", CAUSE)


def test_a_relaunch_is_sent_and_a_back_after_it_is_not(tmp_path, fake_adb):
    android, _, driver, _, observation = gate_run(tmp_path, fake_adb, SECOND_DISPLAY)
    stopped = list(android.stopped)
    driver.send(Relaunch(), observation)
    assert android.stopped != stopped  # the relaunch went out
    assert last_start(tmp_path)["action"]["kind"] == "relaunch"
    observation = driver.observe()
    driver.send(Back(), observation)
    assert android.inputs == []
    assert last_start(tmp_path)["action"]["kind"] == "back"
    end = last_end(tmp_path)
    assert (end["reason"], end["details"]) == ("focus_unknown", CAUSE)


def test_displays_seen_in_the_observation_stay_seen_in_the_gate(tmp_path, fake_adb):
    android, _, driver, _, observation = gate_run(tmp_path, fake_adb, SECOND_DISPLAY)
    android.extra_dumpsys["window"] = ""  # the gate's reads show one display
    driver.send(Back(), observation)
    assert android.inputs == []
    end = last_end(tmp_path)
    assert (end["reason"], end["details"]) == ("focus_unknown", CAUSE)


def test_the_cause_comes_before_the_other_reasons(tmp_path, fake_adb, monkeypatch):
    android, device, driver, _, observation = gate_run(
        tmp_path, fake_adb, SECOND_DISPLAY
    )
    monkeypatch.setattr(device, "keyboard_shown", lambda: True)
    monkeypatch.setattr(device, "foreground", lambda: None)
    driver.send(Back(), observation)
    assert android.inputs == []
    end = last_end(tmp_path)
    assert (end["reason"], end["details"]) == ("focus_unknown", CAUSE)


def test_one_display_with_the_check_off_sends_the_back(tmp_path, fake_adb):
    android, _, driver, _, observation = gate_run(tmp_path, fake_adb, "")
    driver.send(Back(), observation)
    assert [i.kind for i in android.inputs] == ["key"]


def test_a_caller_clock_that_first_shows_two_displays_sends_nothing(tmp_path, fake_adb):
    # The gate's reads show one display; the caller's clock, called after
    # them, reads the foreground on a dump that now shows two. uiprobe's own
    # check, just before the final comparison and after the caller's clock,
    # refuses the BACK.

    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, api=36
    )
    device = Device(adb_server=fake_adb.address, pin=True)
    armed: list[int] = []
    before_flip: list[bool] = []

    class ReadingClock(Clock):
        def monotonic(self) -> float:
            if armed:
                armed[0] += 1
                if armed[0] == 2:  # the call after the gate's reads
                    before_flip.append(displays_seen(device))
                    android.extra_dumpsys["window"] = SECOND_DISPLAY
                    device.foreground()
            return super().monotonic()

    driver, _, observation = _gate_run(
        tmp_path, device, ReadingClock(), policy=Policy(check_tap_window=False)
    )
    # A keyboard shown: the late cause still wins over keyboard_shown.
    driver.device.keyboard_shown = lambda: True
    armed.append(0)
    driver.send(Back(), observation)
    assert before_flip == [False]  # the early check could not see it
    assert android.inputs == []
    end = last_end(tmp_path)
    assert (end["reason"], end["details"]) == ("focus_unknown", CAUSE)


def test_the_last_check_is_not_caller_code(tmp_path, fake_adb, monkeypatch):
    # The last check, just before the final comparison, calls uiprobe's own
    # function, not a method a Device subclass could replace.

    # The module that holds the gate, and the reader it calls.
    gate_module = sys.modules[crawl_driver._Run.gate.__module__]
    calls: list[str] = []
    real = gate_module.displays_seen

    def spy(device: Device) -> bool:
        calls.append(type(device).__name__)
        return real(device)

    # `displays_seen` is read in the module that holds the gate.
    monkeypatch.setattr(gate_module, "displays_seen", spy)
    android, _, driver, _, observation = gate_run(tmp_path, fake_adb, "")
    driver.send(Back(), observation)
    assert calls == ["Device", "Device"]  # the early check and the last one
    source = inspect.getsource(crawl_driver._Run.gate)
    # The last check comes before the final comparison, nothing after it.
    assert source.index("displays_seen(self.device):") < source.index(
        "self.final_check(path"
    )
    tail = source[source.index("self.final_check(path") :]
    assert "displays_seen" not in tail
    assert not hasattr(Device, "_displays_seen")
    assert [i.kind for i in android.inputs] == ["key"]


def test_a_new_run_starts_without_the_displays_seen(tmp_path, fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, api=36
    )
    android.extra_dumpsys["window"] = SECOND_DISPLAY
    device = Device(adb_server=fake_adb.address, pin=True)
    policy = Policy(check_tap_window=False)
    run(device, Clock(), tmp_path / "one", limits=Limits(actions=3), policy=policy)
    assert displays_seen(device)
    assert android.inputs == []
    android.extra_dumpsys["window"] = ""
    run(device, Clock(), tmp_path / "two", limits=Limits(actions=3), policy=policy)
    assert not displays_seen(device)
    assert android.inputs  # the second run, on one display, pressed
