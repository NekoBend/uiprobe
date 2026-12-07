"""The pressing crawl on a screen that cannot be read
(``Policy.on_unreadable_screen``): what it sends, what its gate refuses for a
BACK on such a screen (a blind BACK), and what it records.

Every device is the strict fake; ``FakeAndroid.make_unreadable`` makes every
dump of a screen fail as ``uiautomator dump`` reports a failure.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from tests.crawl_driver.helpers import (
    SHADE,
    SHOP,
    Clock,
    _gate_run,
    _not_sent_reason,
    end_lines,
    lines,
    run,
)
from uiprobe.crawl import Back, Limits, Observation
from uiprobe.crawl_driver import crawl as crawl_run
from uiprobe.crawl_tree import read_tree
from uiprobe.errors import AdbError, DumpError
from uiprobe.guards import Policy
from uiprobe.packageuid import PackageUid

if TYPE_CHECKING:
    from pathlib import Path

    from tests.fake_device import FakeAndroid
    from uiprobe.device import Device

RELAUNCH = Policy(on_unreadable_screen="relaunch")
BACK = Policy(on_unreadable_screen="back")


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
    assert (result.unreadable_screens, result.unreadable_backs) == (0, 0)
    assert not [n for n in _summary_notes(out) if "could not be read" in n]
    skipped = (out / "skipped.jsonl").read_text(encoding="utf-8")
    assert "unreadable_next_screen" not in skipped


# -- relaunch -----------------------------------------------------------------------


def test_relaunch_restarts_the_app_and_never_presses_the_row_again(
    tmp_path, device, android, clock
):
    android.make_unreadable("browse")
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert result.stop_reason == "exhausted"
    taps = [i.point for i in android.inputs if i.kind == "tap" and i.screen == "main"]
    browse = taps[0]  # the first row of main
    assert taps.count(browse) == 1  # pressed once, never again after the restart
    assert len(taps) > 1  # the other rows were pressed
    assert android.stopped == [SHOP, SHOP]  # the first launch, then the relaunch
    starts = _starts(out)
    relaunch = next(s for s in starts if s["action"]["kind"] == "relaunch")
    assert "from_screen_id" not in relaunch
    tap_id = relaunch["action_id"] - 1
    assert relaunch["unreadable_screen"] == {
        "failed_reads": 3,
        "foreground": SHOP,
        "focus": SHOP,
        "after_action_id": tap_id,
    }
    ends = {e["action_id"]: e for e in end_lines(out)}
    assert ends[tap_id]["dump_failed"] is True
    assert ends[relaunch["action_id"]]["dump_failed"] is False
    rows = [
        json.loads(line)
        for line in (out / "skipped.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    marked = [r for r in rows if r["reasons"] == ["unreadable_next_screen"]]
    assert len(marked) == 1
    assert marked[0]["element"]["text"] == "Browse"
    assert (
        result.unreadable_screens,
        result.unreadable_backs,
        result.unreadable_relaunches,
    ) == (1, 0, 1)
    assert _summary_notes(out)[0] == (
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 0, app restarted 1"
    )
    start = json.loads((out / "run-start.json").read_text(encoding="utf-8"))
    assert start["on_unreadable_screen"] == "relaunch"
    assert read_tree(out).warnings == []


def test_relaunch_ends_at_the_relaunch_limit_on_an_app_that_stays_unreadable(
    tmp_path, device, android, clock
):
    android.make_unreadable("main")
    out = tmp_path / "run"
    result = run(device, clock, out, policy=RELAUNCH)
    assert result.stop_reason == "relaunch_limit"
    assert android.stopped == [SHOP] * 4  # the first launch and 3 relaunches
    assert [i for i in android.inputs if i.kind in ("tap", "key")] == []
    relaunches = [s for s in _starts(out) if s["action"]["kind"] == "relaunch"]
    assert len(relaunches) == 3
    # the launch led there, then each relaunch: no row was pressed
    assert [r["unreadable_screen"]["after_action_id"] for r in relaunches] == [
        1,
        2,
        3,
    ]
    assert read_tree(out).warnings == []


# -- back ---------------------------------------------------------------------------


def test_back_presses_back_on_the_apps_unreadable_screen_and_pauses_after_it(
    tmp_path, device, android, clock
):
    android.make_unreadable("browse")
    out = tmp_path / "run"
    result = run(device, clock, out, policy=BACK, settle=0.5)
    assert result.stop_reason == "exhausted"
    assert _keys(android)[0] == "browse"  # the blind BACK, on the unreadable one
    assert android.stopped == [SHOP]  # nothing was restarted
    starts = _starts(out)
    back = next(s for s in starts if "unreadable_screen" in s)
    assert back["action"] == {"kind": "back"}
    assert "from_screen_id" not in back
    assert back["unreadable_screen"]["foreground"] == SHOP
    ends = {e["action_id"]: e for e in end_lines(out)}
    assert ends[back["action_id"]]["dump_failed"] is False  # landed on main
    # one pause per tap and BACK, the blind BACK included
    sent = [i for i in android.inputs if i.kind in ("tap", "key")]
    assert sum(clock.pauses) == pytest.approx(0.5 * len(sent))  # 0.1 steps
    assert (result.unreadable_backs, result.unreadable_relaunches) == (1, 0)
    assert _summary_notes(out)[0] == (
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 1, app restarted 0"
    )
    assert read_tree(out).warnings == []


def test_back_restarts_the_app_when_the_tap_window_check_is_off(
    tmp_path, device, android, clock
):
    android.make_unreadable("browse")
    out = tmp_path / "run"
    policy = Policy(on_unreadable_screen="back", check_tap_window=False)
    result = run(device, clock, out, policy=policy)
    assert "browse" not in _keys(android)
    assert result.unreadable_relaunches == 1


def test_a_refused_blind_back_ends_the_run_with_its_note(
    tmp_path, device, android, clock, monkeypatch
):
    android.make_unreadable("browse")
    original = device.tap

    def tap_then_shade(point, _send_by=None, _epoch=None):
        result = original(point, _send_by=_send_by, _epoch=_epoch)
        if android.screen.name == "browse":
            android.focus_window = (SHADE.title, SHADE.owner)
        return result

    monkeypatch.setattr(device, "tap", tap_then_shade)
    out = tmp_path / "run"
    result = run(device, clock, out, policy=BACK)
    assert result.stop_reason == "not_sent"
    assert _keys(android) == []
    assert dict(result.not_sent) == {"focus_other": 1}
    notes = _summary_notes(out)
    assert notes == [
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 0, app restarted 0",
        "back on a screen that could not be read was not sent: focus_other",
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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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
    driver, _, _ = _gate_run(tmp_path, device, clock, policy=BACK)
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
    result = run(device, clock, tmp_path / "run", policy=BACK)
    assert result.stop_reason == "dump_failed_repeatedly"
    assert _keys(android) == []


# -- the gate of a blind BACK: every refusal sends nothing ---------------------------


def _blind(tmp_path, device, android, clock, *, policy=BACK):
    """A run after its launch with main unreadable, and the failed read."""
    driver, _, _ = _gate_run(tmp_path, device, clock, policy=policy)
    android.make_unreadable("main")
    observation = driver.observe()
    assert observation.screen is None
    assert observation.reads_intact
    return driver, observation


def _end(tmp_path) -> dict[str, object]:
    return lines(tmp_path / "run" / "transitions.jsonl")[-1]


def test_a_blind_back_goes_out_when_every_check_holds(tmp_path, device, android, clock):
    driver, observation = _blind(tmp_path, device, android, clock)
    driver.send(Back(), observation)
    assert _keys(android) == ["main"]
    assert _not_sent_reason(tmp_path) is None


def test_a_blind_back_needs_the_tap_window_check_on_several_displays(
    tmp_path, device, android, clock
):
    from tests.device.test_display_focus import SECOND_DISPLAY

    policy = Policy(on_unreadable_screen="back", check_tap_window=False)
    driver, observation = _blind(tmp_path, device, android, clock, policy=policy)
    android.extra_dumpsys["window"] = SECOND_DISPLAY
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "focus_unknown"


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("foreground", "foreground_unknown"),
        ("focused_window", "focus_unknown"),
        ("keyboard_shown", "keyboard_unknown"),
    ],
)
def test_a_blind_back_is_not_sent_when_a_read_fails(
    tmp_path, device, android, clock, monkeypatch, name, reason
):
    driver, observation = _blind(tmp_path, device, android, clock)
    monkeypatch.setattr(device, name, lambda: None)
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == reason


def test_a_blind_back_is_not_sent_while_the_keyboard_is_shown(
    tmp_path, device, android, clock, monkeypatch
):
    driver, observation = _blind(tmp_path, device, android, clock)
    monkeypatch.setattr(device, "keyboard_shown", lambda: True)
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "keyboard_shown"


def test_a_blind_back_is_not_sent_when_another_window_has_the_focus(
    tmp_path, device, android, clock
):
    driver, observation = _blind(tmp_path, device, android, clock)
    android.focus_window = (SHADE.title, SHADE.owner)
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "focus_other"


def test_a_blind_back_is_not_sent_when_another_app_is_in_front(
    tmp_path, device, android, clock, monkeypatch
):
    driver, observation = _blind(tmp_path, device, android, clock)
    monkeypatch.setattr(device, "foreground", lambda: "com.example.other")
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "focus_other"


def test_a_blind_back_is_not_sent_to_a_package_of_also_target(
    tmp_path, device, android, clock
):
    # Decided with the app in front, the focus then belongs to a listed
    # package: only the app itself takes a blind BACK.
    driver, observation = _blind(tmp_path, device, android, clock)
    android.focus_window = ("com.example.other/.One", "com.example.other")
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "focus_other"


@pytest.mark.parametrize(
    ("setup", "detail"),
    [
        ("user_10", "target_user"),
        ("other_uid", "target_uid"),
        ("owner_uid_unread", "target_uid"),
        ("uid_changed", "target_uid"),
        ("uid_unread_at_start", "target_uid"),
    ],
)
def test_a_blind_back_needs_user_0_and_the_apps_uid_read_again(
    tmp_path, device, android, clock, monkeypatch, setup, detail
):
    driver, observation = _blind(tmp_path, device, android, clock)
    real = device.focused_window()
    assert real is not None
    if setup == "user_10":
        android.focus_user = 10
    elif setup == "other_uid":
        android.focus_owner_uid = android.uid_of(SHOP) + 1
    elif setup == "owner_uid_unread":
        # a navigation BACK accepts this; a blind BACK does not
        monkeypatch.setattr(
            device, "focused_window", lambda: real._replace(owner_uid=None)
        )
    elif setup == "uid_changed":
        assert driver.app_uid is not None
        changed = PackageUid(driver.app_uid.uid + 1, driver.app_uid.shared)
        monkeypatch.setattr(device, "package_uid", lambda _package: changed)
    else:
        driver.app_uid = None
    # the observation's own focus is the one the gate reads, so only these
    # checks can refuse
    driver.focus = device.focused_window()
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "focus_other"
    assert _end(tmp_path)["details"] == {"unreadable": detail}


def test_a_blind_back_is_not_sent_when_the_window_changed_since_the_read(
    tmp_path, device, android, clock
):
    driver, observation = _blind(tmp_path, device, android, clock)
    android.show("detail")  # another window of the app, also unread
    driver.send(Back(), observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "changed_before_send"


def test_a_blind_back_is_withdrawn_when_the_pin_moved_since_the_read(
    tmp_path, device, android, clock, monkeypatch
):
    driver, observation = _blind(tmp_path, device, android, clock)
    taken: list[object] = []
    monkeypatch.setattr(driver, "withdraw", taken.append)
    device._epoch += 1  # an event on the pin after the observation
    action = Back()
    driver.send(action, observation)
    assert _keys(android) == []
    assert _not_sent_reason(tmp_path) == "device_reconnected"
    assert taken == [action]


def test_the_observation_of_a_refused_taps_failed_gate_dump_is_clean(
    tmp_path, device, android, clock
):
    from uiprobe.crawl import Tap

    driver, engine, observation = _gate_run(tmp_path, device, clock, policy=BACK)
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
        device, Clock(), tmp_path / "run", policy=BACK, limits=Limits(actions=2)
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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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


# -- the BACK itself: counted and the watch ended before the pause ---------------------


def test_ctrl_c_in_the_pause_after_a_blind_back_still_counts_it(
    tmp_path, device, android
):
    android.make_unreadable("browse")
    clock = Clock()

    def sleep(seconds):
        if any(i.kind == "key" for i in android.inputs):
            raise KeyboardInterrupt
        clock.sleep(seconds)

    out = tmp_path / "run"
    with pytest.raises(KeyboardInterrupt):
        crawl_run(
            device,
            SHOP,
            out,
            policy=BACK,
            limits=Limits(),
            settle=0.5,
            clock=clock.monotonic,
            sleep=sleep,
        )
    assert _keys(android) == ["browse"]
    assert _summary_notes(out)[0] == (
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 1, app restarted 0"
    )


def test_an_open_switch_row_watch_ends_when_the_blind_back_is_sent(
    tmp_path, device, android, clock, monkeypatch
):
    from uiprobe.crawl import CrawlEngine

    android.make_unreadable("browse")
    order: list[str] = []
    real = CrawlEngine.interrupt_row_parts

    def interrupt(self, reason):
        order.append(f"interrupt: {reason}")
        return real(self, reason)

    monkeypatch.setattr(CrawlEngine, "interrupt_row_parts", interrupt)

    def sleep(seconds):
        if any(i.kind == "key" for i in android.inputs):
            order.append("pause")
        clock.sleep(seconds)

    crawl_run(
        device,
        SHOP,
        tmp_path / "run",
        policy=BACK,
        limits=Limits(),
        settle=0.5,
        clock=clock.monotonic,
        sleep=sleep,
    )
    assert order[0] == "interrupt: a screen could not be read"
    assert order[1] == "pause"  # before the pause and before any read after it


def test_a_recovery_drops_the_scroll_a_read_would_be_written_under(
    tmp_path, device, android, clock
):
    driver, observation = _blind(tmp_path, device, android, clock)
    driver.scrolled = 5  # a scroll whose result screen was never read
    driver.send(Back(), observation)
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


def test_a_blind_back_taken_back_at_dispatch_is_not_counted(
    tmp_path, device, android, clock, monkeypatch
):
    from uiprobe.device import PIN_NOT_PROVEN
    from uiprobe.errors import DeviceNotFoundError

    android.make_unreadable("browse")
    real = device.key
    calls = {"n": 0}

    def key(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise DeviceNotFoundError("again", details={"reason": PIN_NOT_PROVEN})
        return real(*args, **kwargs)

    monkeypatch.setattr(device, "key", key)
    result = run(device, clock, tmp_path / "run", policy=BACK)
    assert calls["n"] == 1
    assert _keys(android) == []
    # taken back: the reads before it do not count again, and nothing was
    # counted for it
    assert result.stop_reason == "dump_failed_repeatedly"
    assert result.unreadable_screens == 0


# -- the streak is bound to the window; the restart's records --------------------------


@pytest.mark.parametrize("policy", [RELAUNCH, BACK])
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
    assert _summary_notes(out)[0] == (
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 0, app restarted 0"
    )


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
    assert _summary_notes(out)[0] == (
        "screens that could not be read (3 failed dumps in a row): 1;"
        " BACK sent 0, app restarted 0"
    )
