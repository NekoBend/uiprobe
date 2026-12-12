"""The pressing crawl on a screen that cannot be read
(``Policy.on_unreadable_screen``): when it restarts the app, when it stops as
before, and what it records.

Every device is the strict fake; ``FakeAndroid.make_unreadable`` makes every
dump of a screen fail as ``uiautomator dump`` reports a failure.
"""

from __future__ import annotations

import itertools
import json
from typing import TYPE_CHECKING, Any

import pytest

from tests.crawl_driver.helpers import (
    SHOP,
    Clock,
    _gate_run,
    end_lines,
    lines,
    run,
)
from uiprobe.crawl import Limits, Observation, Relaunch
from uiprobe.crawl_tree import read_tree
from uiprobe.errors import AdbError, DumpError
from uiprobe.guards import Policy

if TYPE_CHECKING:
    from pathlib import Path

    from tests.fake_device import FakeAndroid
    from uiprobe.device import Device

RELAUNCH = Policy(on_unreadable_screen="relaunch")
RESTARTED_NOTE = (
    "a screen could not be read (3 failed dumps in a row): the app was restarted"
    " once and the run ended there; a new run continues the crawl"
)
NOT_SENT_NOTE = (
    "a screen could not be read (3 failed dumps in a row): the restart of the"
    " app was decided but not sent or not answered"
)


def person_line(words: str) -> str:
    return (
        f"uiprobe: the crawl stopped and needs a person: {words};"
        " fix the device, then start a new run"
    )


def _starts(out: Path) -> list[dict[str, Any]]:
    return [
        r
        for r in lines(out / "transitions.jsonl")
        if r["schema"] == "uiprobe.transition_start/1"
    ]


def _keys(android: FakeAndroid) -> list[str]:
    return [i.screen for i in android.inputs if i.kind == "key"]


def _summary_notes(out: Path) -> list[str]:
    """The notes of summary.txt (each written as ``Note: "<note>"``)."""
    text = (out / "summary.txt").read_text(encoding="utf-8")
    return [
        line.removeprefix('Note: "').removesuffix('"')
        for line in text.splitlines()
        if line.startswith("Note: ")
    ]


# -- the default: as before --------------------------------------------------------


def test_by_default_an_unreadable_screen_ends_the_run_as_before(
    tmp_path, device, android, clock
):
    android.make_unreadable("browse")
    out = tmp_path / "run"
    result = run(device, clock, out)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []
    assert android.stopped == [SHOP]  # only the first launch's force-stop
    start = json.loads((out / "run-start.json").read_text(encoding="utf-8"))
    assert "on_unreadable_screen" not in start
    assert all("unreadable_screen" not in s for s in _starts(out))
    assert (result.unreadable_screens, result.unreadable_relaunches) == (0, 0)
    # No note about a restart: only the line that says a person is needed.
    assert _summary_notes(out) == [person_line("the screen could not be read")]
    skipped = (out / "skipped.jsonl").read_text(encoding="utf-8")
    assert "unreadable_next_screen" not in skipped


# -- relaunch -----------------------------------------------------------------------


def test_relaunch_restarts_the_app_once_and_ends_the_run(
    tmp_path, device, android, clock
):
    android.make_unreadable("browse")
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert result.stop_reason == "unreadable_restarted"
    assert android.stopped == [SHOP, SHOP]  # the first launch, then the restart
    starts = _starts(out)
    relaunch = starts[-1]  # nothing was started after the restart
    assert relaunch["action"] == {"kind": "relaunch"}
    assert "from_screen_id" not in relaunch
    tap_id = relaunch["action_id"] - 1
    assert relaunch["unreadable_screen"] == {
        "failed_reads": 3,
        "foreground": SHOP,
        "focus": SHOP,
        "after_action_id": tap_id,
    }
    # one tap (Browse) and nothing pressed, scrolled or sent after the restart
    assert [i.kind for i in android.inputs] == ["tap"]
    ends = {e["action_id"]: e for e in end_lines(out)}
    assert ends[tap_id]["dump_failed"] is True
    # the one read after the restart is for the record
    assert ends[relaunch["action_id"]]["dump_failed"] is False
    assert (result.unreadable_screens, result.unreadable_relaunches) == (1, 1)
    assert _summary_notes(out) == [RESTARTED_NOTE]
    start = json.loads((out / "run-start.json").read_text(encoding="utf-8"))
    assert start["on_unreadable_screen"] == "relaunch"
    run_json = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run_json["stop_reason"] == "unreadable_restarted"
    assert read_tree(out).warnings == []


def test_an_app_that_stays_unreadable_is_restarted_once(
    tmp_path, device, android, clock
):
    android.make_unreadable("main")
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert result.stop_reason == "unreadable_restarted"
    assert android.stopped == [SHOP] * 2  # the first launch and one restart
    assert android.inputs == []
    relaunches = [s for s in _starts(out) if s["action"]["kind"] == "relaunch"]
    assert [r["unreadable_screen"]["after_action_id"] for r in relaunches] == [1]
    ends = {e["action_id"]: e for e in end_lines(out)}
    assert ends[2]["dump_failed"] is True  # still unreadable: for the record
    assert read_tree(out).warnings == []


def test_a_refused_recovery_relaunch_ends_the_run_with_its_note(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    counts = _count_failed_dumps(device, monkeypatch)
    real = device.foreground
    calls = {"after": 0}

    def foreground():
        if counts["failed"] == 3:
            calls["after"] += 1
            if calls["after"] > 1:  # the relaunch's gate, after the 3rd read
                return "com.example.other"
        return real()

    monkeypatch.setattr(device, "foreground", foreground)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert result.stop_reason == "not_sent"
    assert android.stopped == [SHOP]  # nothing more was force-stopped
    assert dict(result.not_sent) == {"changed_before_send": 1}
    assert _summary_notes(out) == [
        NOT_SENT_NOTE,
        "relaunch on a screen that could not be read was not sent: changed_before_send",
        person_line("an app restart was refused at the last check"),
    ]
    assert read_tree(out).warnings == []


# -- what keeps the stop ------------------------------------------------------------


def _dump_with(device: Device, monkeypatch, error, *, move: bool) -> None:
    """Make every dump fail with `error` once the app is past its first read,
    moving the pin's epoch first when `move` (as a timeout does)."""
    real = device.dump
    calls = {"n": 0}

    def dump():
        calls["n"] += 1
        if calls["n"] == 1:
            return real()
        if move:
            device._epoch += 1  # what a failed pinned request does
        raise error

    monkeypatch.setattr(device, "dump", dump)


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize("move", [True, False], ids=["epoch_moved", "epoch_kept"])
def test_a_dump_timeout_keeps_the_stop(
    tmp_path, device, android, clock, monkeypatch, policy, move
):
    # A timeout always moves the epoch on a real device; even one that did not
    # is never counted as clean.
    timeout = DumpError("uiautomator dump timed out", details={"reason": "timeout"})
    _dump_with(device, monkeypatch, timeout, move=move)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=policy)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []
    assert android.stopped == [SHOP]
    assert result.unreadable_screens == 0


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_an_adb_error_in_the_dump_ends_with_an_error_and_sends_nothing(
    tmp_path, device, android, clock, monkeypatch, policy
):
    _dump_with(device, monkeypatch, AdbError("gone"), move=False)
    out = tmp_path / "run"
    with pytest.raises(AdbError):
        run(device, clock, out, policy=policy)
    assert _keys(android) == []
    assert android.stopped == [SHOP]


def test_a_failed_dump_with_an_epoch_move_is_not_clean(
    tmp_path, device, android, clock, monkeypatch
):
    driver, _, _ = _gate_run(tmp_path, device, clock, policy=RELAUNCH)
    android.make_unreadable("main")
    assert driver.observe().reads_intact is True

    def moved():
        device._epoch += 1  # what a failed pinned request does
        raise DumpError("failed")

    monkeypatch.setattr(device, "dump", moved)
    assert driver.observe().reads_intact is False


def test_an_unknown_foreground_keeps_the_stop(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    real = device.foreground

    def foreground():
        return None if android.screen.name == "browse" else real()

    monkeypatch.setattr(device, "foreground", foreground)
    result = run(device, clock, tmp_path / "run", policy=RELAUNCH)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []


def _unreadable_read(tmp_path, device, android, clock):
    """A run after its launch with main unreadable, and the failed read."""
    driver, _, _ = _gate_run(tmp_path, device, clock, policy=RELAUNCH)
    android.make_unreadable("main")
    observation = driver.observe()
    assert observation.screen is None
    assert observation.reads_intact
    return driver, observation


def test_the_observation_of_a_refused_taps_failed_gate_dump_is_clean(
    tmp_path, device, android, clock
):
    from uiprobe.crawl import Tap

    driver, engine, observation = _gate_run(tmp_path, device, clock, policy=RELAUNCH)
    tap = engine.next(observation)
    assert isinstance(tap, Tap)
    android.make_unreadable("main")
    refused, fresh = driver.send(tap, observation)
    assert refused == "changed_before_press"
    assert isinstance(fresh, Observation)
    assert fresh.screen is None
    assert fresh.reads_intact


def test_the_limits_of_the_run_still_hold(tmp_path, device, android):
    android.make_unreadable("browse")
    result = run(
        device, Clock(), tmp_path / "run", policy=RELAUNCH, limits=Limits(actions=2)
    )
    assert result.stop_reason == "max_actions"
    assert _keys(android) == []


# -- the streak is bound to the pin epoch and the app in front -------------------------


def _count_failed_dumps(device, monkeypatch) -> dict[str, int]:
    """Count the dumps that failed (a failed dump is ``None`` to the driver)."""
    real = device.dump
    counts = {"failed": 0}

    def dump():
        try:
            return real()
        except DumpError:
            counts["failed"] += 1
            raise

    monkeypatch.setattr(device, "dump", dump)
    return counts


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_failed_reads_at_epochs_0_0_1_send_nothing(
    tmp_path, device, android, clock, monkeypatch, policy
):
    # The device is proven again between the second and the third failed
    # read (the pin check moves the epoch before the third read begins): the
    # third read is clean at its own epoch, and the run stops as before.
    android.make_unreadable("browse")
    counts = _count_failed_dumps(device, monkeypatch)
    real_check = device.check_pin
    moved = {"done": False}

    def check_pin(*args, **kwargs):
        if counts["failed"] == 2 and not moved["done"]:
            moved["done"] = True
            device._epoch += 1  # an event on the pin, proven the same device
        return real_check(*args, **kwargs)

    monkeypatch.setattr(device, "check_pin", check_pin)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=policy)
    assert moved["done"]
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []
    assert android.stopped == [SHOP]
    assert result.unreadable_screens == 0


@pytest.mark.parametrize("policy", [RELAUNCH])
@pytest.mark.parametrize("front", ["com.example.other", None])
@pytest.mark.parametrize("which", [1, 2, 3])
def test_a_changed_or_unknown_app_in_front_on_one_read_keeps_the_stop(
    tmp_path, device, android, clock, monkeypatch, policy, front, which
):
    android.make_unreadable("browse")
    counts = _count_failed_dumps(device, monkeypatch)
    real = device.foreground

    def foreground():
        # the foreground is read right after the dump of each observation
        if counts["failed"] == which and android.screen.name == "browse":
            return front
        return real()

    monkeypatch.setattr(device, "foreground", foreground)
    result = run(device, clock, tmp_path / "run", policy=policy)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []
    assert android.stopped == [SHOP]


def test_a_recovery_drops_the_scroll_a_read_would_be_written_under(
    tmp_path, device, android, clock
):
    driver, observation = _unreadable_read(tmp_path, device, android, clock)
    driver.scrolled = 5  # a scroll whose result screen was never read
    driver.send(Relaunch(), observation)
    assert driver.scrolled is None


# -- which failed dumps count ----------------------------------------------------------


@pytest.mark.parametrize(
    ("xml", "acts"),
    [
        (b"", True),  # the dump file was missing or empty
        (b"   \n", True),
        (b"<hierarchy rotation='0'><node", False),  # the parser refuses it
        (b"<other/>", False),
    ],
    ids=["empty", "blank", "malformed", "not_a_hierarchy"],
)
def test_only_a_dump_that_did_not_come_out_counts(
    tmp_path, device, android, clock, monkeypatch, xml, acts
):
    real = device._dump_xml

    def dump_xml():
        if android.screen.name == "browse":
            return xml
        return real()

    monkeypatch.setattr(device, "_dump_xml", dump_xml)
    result = run(device, clock, tmp_path / "run", policy=RELAUNCH)
    if acts:
        assert result.unreadable_relaunches == 1
        assert android.stopped == [SHOP, SHOP]
    else:
        assert result.stop_reason == "dump_failed_repeatedly"
        assert android.stopped == [SHOP]
        assert result.unreadable_screens == 0


@pytest.mark.usefixtures("android")
def test_the_error_of_a_missing_dump_file_is_unchanged(device, monkeypatch):
    from uiprobe.device.reads import _NoDumpError

    monkeypatch.setattr(device, "_dump_xml", lambda: b"")
    with pytest.raises(DumpError) as caught:
        device.dump()
    assert isinstance(caught.value, _NoDumpError)
    assert caught.value.code == "dump_failed"
    assert caught.value.message == "UI dump is not well-formed XML"


# -- the relaunch: the watch ends at the send, and the counts ------------------------


@pytest.mark.parametrize("unreadable", [True, False], ids=["recovery", "ordinary"])
def test_an_open_switch_row_watch_ends_at_the_force_stop_of_a_recovery_only(
    tmp_path, device, android, clock, monkeypatch, unreadable
):
    from uiprobe.crawl import CrawlEngine

    if unreadable:
        android.make_unreadable("browse")
    else:
        # the first tap brings a screen of another app: an ordinary relaunch
        real_tap = device.tap

        def tap(point, _send_by=None, _epoch=None):
            result = real_tap(point, _send_by=_send_by, _epoch=_epoch)
            if "ext1" not in android.stack:
                android.show("ext1")
            return result

        monkeypatch.setattr(device, "tap", tap)
    order: list[str] = []
    real_interrupt = CrawlEngine.interrupt_row_parts

    def interrupt(self, reason):
        order.append(f"interrupt: {reason}")
        return real_interrupt(self, reason)

    monkeypatch.setattr(CrawlEngine, "interrupt_row_parts", interrupt)
    real_launch = device._launch_component

    def launch(*args, **kwargs):
        order.append("start")
        return real_launch(*args, **kwargs)

    monkeypatch.setattr(device, "_launch_component", launch)
    real_dump = device.dump

    def dump():
        order.append("read")
        return real_dump()

    monkeypatch.setattr(device, "dump", dump)
    real_stop = device.stop_app

    def stop_app(*args, **kwargs):
        order.append("force-stop")
        return real_stop(*args, **kwargs)

    monkeypatch.setattr(device, "stop_app", stop_app)
    run(device, clock, tmp_path / "run", policy=RELAUNCH)
    second = [i for i, step in enumerate(order) if step == "force-stop"][1]
    if unreadable:
        # the watch ends as soon as the force-stop went out, before the start
        assert order[second : second + 4] == [
            "force-stop",
            "interrupt: the app was started again",
            "start",
            "read",
        ]
    else:
        # an ordinary relaunch is left as on main: the engine ends the watch
        # when it is given the next read
        assert order[second : second + 3] == ["force-stop", "start", "read"]
        assert not [step for step in order if step.startswith("interrupt")]


def test_a_recovery_taken_back_at_dispatch_is_not_counted(
    tmp_path, device, android, clock, monkeypatch
):
    from uiprobe.device import PIN_NOT_PROVEN
    from uiprobe.errors import DeviceNotFoundError

    android.make_unreadable("browse")
    real = device.stop_app
    calls = {"n": 0}

    def stop_app(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:  # the recovery's force-stop
            raise DeviceNotFoundError("again", details={"reason": PIN_NOT_PROVEN})
        return real(*args, **kwargs)

    monkeypatch.setattr(device, "stop_app", stop_app)
    result = run(device, clock, tmp_path / "run", policy=RELAUNCH)
    assert calls["n"] == 2
    assert android.stopped == [SHOP]
    # taken back: the reads before it do not count again, and nothing was
    # counted for it
    assert result.stop_reason == "dump_failed_repeatedly"
    assert result.unreadable_screens == 0
    # The stop followed a reconnect: the command sends no vibration for it.
    assert result.stop_after_reconnect is True
    assert result.needs_person == "the screen could not be read"


# -- the streak is bound to the window; the restart's records --------------------------


@pytest.mark.parametrize("policy", [RELAUNCH])
def test_two_failures_in_browse_and_one_in_detail_send_nothing(
    tmp_path, device, android, clock, monkeypatch, policy
):
    android.make_unreadable("browse", "detail")
    counts = _count_failed_dumps(device, monkeypatch)
    real_check = device.check_pin
    switched = {"done": False}

    def check_pin(*args, **kwargs):
        if counts["failed"] == 2 and not switched["done"]:
            switched["done"] = True
            android.show("detail")  # another activity's window, same app
        return real_check(*args, **kwargs)

    monkeypatch.setattr(device, "check_pin", check_pin)
    result = run(device, clock, tmp_path / "run", policy=policy)
    assert switched["done"]
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []
    assert android.stopped == [SHOP]
    assert result.unreadable_screens == 0


def test_a_restart_that_expired_at_dispatch_is_not_recorded_as_one(
    tmp_path, device, android, clock, monkeypatch
):
    from uiprobe.crawl import CrawlEngine
    from uiprobe.device import SEND_STOPPED
    from uiprobe.errors import DeviceNotFoundError

    android.make_unreadable("browse")
    interrupts: list[str] = []
    real_interrupt = CrawlEngine.interrupt_row_parts

    def interrupt(self, reason):
        interrupts.append(reason)
        return real_interrupt(self, reason)

    monkeypatch.setattr(CrawlEngine, "interrupt_row_parts", interrupt)
    real_stop = device.stop_app
    calls = {"n": 0}

    def stop_app(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:  # the recovery's force-stop: the time is up
            raise DeviceNotFoundError(
                "too late", details={"reason": SEND_STOPPED, "why": "time_limit"}
            )
        return real_stop(*args, **kwargs)

    monkeypatch.setattr(device, "stop_app", stop_app)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert android.stopped == [SHOP]  # only the first launch's force-stop
    assert interrupts == []
    assert result.unreadable_relaunches == 0
    assert _summary_notes(out)[0] == (NOT_SENT_NOTE)


def test_ctrl_c_between_the_force_stop_and_the_start_still_counts_the_screen(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    real_check = device.check_pin

    def check_pin(*args, **kwargs):
        if len(android.stopped) == 2:  # the recovery's force-stop went out
            raise KeyboardInterrupt
        return real_check(*args, **kwargs)

    monkeypatch.setattr(device, "check_pin", check_pin)
    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        run(device, clock, out, policy=RELAUNCH)
    assert android.stopped == [SHOP, SHOP]
    assert _summary_notes(out)[0] == (NOT_SENT_NOTE)


def test_a_window_switch_right_after_the_first_failed_dump_resets_the_streak(
    tmp_path, device, android, clock, monkeypatch
):
    # Browse could not be read, and Detail came up between that dump and the
    # read of the focused window: the window before the dump and the one after
    # differ, so that read is not clean, and two failed reads on Detail are
    # not three.
    android.make_unreadable("browse", "detail")
    real = device.dump
    counts = {"failed": 0}

    def dump():
        try:
            return real()
        except DumpError:
            counts["failed"] += 1
            if counts["failed"] == 1:
                android.show("detail")
            raise

    monkeypatch.setattr(device, "dump", dump)
    result = run(device, clock, tmp_path / "run", policy=RELAUNCH)
    assert counts["failed"] == 3
    assert result.stop_reason == "dump_failed_repeatedly"
    assert android.stopped == [SHOP]
    assert result.unreadable_screens == 0


@pytest.mark.parametrize("policy", [Policy(), RELAUNCH], ids=["stop", "relaunch"])
def test_only_relaunch_reads_the_focus_before_each_dump(
    tmp_path, device, clock, monkeypatch, policy
):
    # The default reads what main read: in an observation the dump follows
    # the pin check directly. With "relaunch" the focused window comes between.
    order: list[str] = []
    for name in ("check_pin", "dump", "focused_window"):
        real = getattr(device, name)

        def spy(*args, _real=real, _name=name, **kwargs):
            order.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(device, name, spy)
    run(device, clock, tmp_path / "run", policy=policy, limits=Limits(actions=3))
    pairs = list(itertools.pairwise(order))
    direct = pairs.count(("check_pin", "dump"))
    if policy.on_unreadable_screen == "stop":
        assert direct > 0
    else:
        assert direct == 0
        assert pairs.count(("check_pin", "focused_window")) > 0


# -- the counts: the screen when decided, the restart when its start is answered ---


def test_ctrl_c_in_the_gate_of_a_recovery_still_counts_the_screen(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    counts = _count_failed_dumps(device, monkeypatch)
    real = device.foreground
    calls = {"after": 0}

    def foreground():
        if counts["failed"] == 3:
            calls["after"] += 1
            if calls["after"] > 1:  # the relaunch's gate, after the 3rd read
                raise KeyboardInterrupt
        return real()

    monkeypatch.setattr(device, "foreground", foreground)
    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        run(device, clock, out, policy=RELAUNCH)
    assert android.stopped == [SHOP]
    assert _summary_notes(out)[0] == (NOT_SENT_NOTE)


def test_an_interrupt_after_the_start_was_answered_still_counts_the_restart(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    real = device.foreground

    def foreground():
        # the wait for the app in front after the recovery's start
        if len(android.stopped) == 2 and device._starts_answered == 2:
            raise KeyboardInterrupt
        return real()

    monkeypatch.setattr(device, "foreground", foreground)
    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        run(device, clock, out, policy=RELAUNCH)
    assert android.stopped == [SHOP, SHOP]
    assert _summary_notes(out)[0] == (RESTARTED_NOTE)


def test_ctrl_c_right_after_the_decision_still_counts_the_screen(
    tmp_path, device, android, clock, monkeypatch
):
    # Ctrl+C while the loop writes the skip rows of the read the restart was
    # decided on: the restart was decided, so it is counted.
    from uiprobe.crawl_driver import _Run

    android.make_unreadable("browse")
    real = _Run.write_skips

    def write_skips(self, *screens, tap=None):
        pending = self.engine._pending
        if pending is not None and pending.unreadable:
            raise KeyboardInterrupt
        return real(self, *screens, tap=tap)

    monkeypatch.setattr(_Run, "write_skips", write_skips)
    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        run(device, clock, out, policy=RELAUNCH)
    assert android.stopped == [SHOP]  # nothing was sent for it
    assert _summary_notes(out) == [NOT_SENT_NOTE]
