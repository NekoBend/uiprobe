"""Tests for where `Device.paste_text` stops, and for a verdict it leaves open.

The paste key must not be sent when the app, the window or the connection
changed after the checks, or when the time ran out; and a field whose text does
not settle whether the paste worked is reported as not verified. Every device
is a strict `FakeAndroid`, which refuses any command the route does not need.
"""

from __future__ import annotations

import contextlib
import re
import threading
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from adbguest.clipjar import DEVICE_JAR
from adbwire import adb, pin
from adbwire.errors import InputFailedError
from adbwire.select import IDENTITY_COMMAND
from stateset import clipboard as stateset_clipboard
from tests.adbwire.fake_adb_server import Reset
from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device
from uidrive.clipboard import PasteInterrupted
from uiprobe.errors import (
    DeviceNotFoundError,
    ElementNotFoundError,
    UiprobeError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

SERIAL = "emulator-5554"
TRANSPORT = 7
SHOP = "com.example.shop"
OTHER = "com.example.other"
TEXT = "日本語テスト"
EDIT = "android.widget.EditText"
# The title `FakeAndroid` gives the window of the form.
FORM_WINDOW = f"{SHOP}/{SHOP}.Main"
READ = "shell:dumpsys window"
JAR_NOTE = f"the helper jar may remain on the device at {DEVICE_JAR}"


def query(text: str = "", *, hint: str = "") -> El:
    return El(
        (10, 100, 300, 160),
        text=text,
        hint=hint,
        rid=f"{SHOP}:id/query",
        cls=EDIT,
        focusable=True,
        focused=True,
    )


def make_android(fake_adb, field_text: str = "") -> FakeAndroid:
    """A form with one focused field, and the same form in another app."""
    return FakeAndroid(
        fake_adb,
        SERIAL,
        (
            Screen("main", f"{SHOP}/.Main", (query(field_text),), keyboard=True),
            Screen("other", f"{OTHER}/.Main", (query(),)),
        ),
        start="main",
        clipboard=True,
        transport_id=TRANSPORT,
    )


@pytest.fixture
def android(fake_adb) -> FakeAndroid:
    return make_android(fake_adb)


@pytest.fixture
def device(android, fake_adb) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def paste_error(device, text: str = TEXT) -> UiprobeError:
    """The error of a paste; it never holds the text."""
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(text, package=SHOP)
    error = caught.value
    assert text not in f"{error!r} {error.message} {error.details}"
    return error


def is_cleanup(service: str) -> bool:
    """Whether `service` is the one command that removes the helper's file."""
    return service.startswith("shell:if [ ") and f"rm -f {DEVICE_JAR};" in service


def after_the_last_read(fake_adb) -> list[str]:
    """Every request after the last read of the window or the activity."""
    last = max(i for i, r in enumerate(fake_adb.requests) if r == READ)
    return fake_adb.requests[last + 1 :]


def assert_nothing_sent(fake_adb, android) -> None:
    """No file, no helper, no text and no input reached the device."""
    assert "sync:" not in fake_adb.requests
    assert not [r for r in fake_adb.requests if DEVICE_JAR in r]
    assert fake_adb.pushes == []
    assert android.helper_starts == 0
    assert android.clipboard is None
    assert android.inputs == []


def assert_no_key(fake_adb, android) -> None:
    """The text was on the clipboard, was cleared, and the key was never sent."""
    assert not [r for r in fake_adb.requests if "input keyevent" in r]
    assert android.inputs == []
    assert android.clipboard_log == ["set", "cleared"]
    assert android.screens["main"].elements[0].text == ""


def change_form(android, **changes) -> None:
    """Replace attributes of the form's screen; the rest of it stays."""
    android._screens["main"] = replace(android.screens["main"], **changes)


def renumber(fake_adb, number: int) -> None:
    """The adb server lists the same device under another transport number."""
    fake_adb.devices[0]["transport_id"] = number


# --- the app or the window changed around a dump ---


def other_activity(android) -> None:
    """Another app's activity is in front; the window with focus is still ours."""
    android.focus_window = (FORM_WINDOW, SHOP)
    android.show("other")


def test_another_apps_activity_behind_the_window_sends_nothing(
    device, android, fake_adb
):
    android.dump_hooks[1] = lambda: other_activity(android)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == f"{SHOP} is not the app in front; nothing was sent"
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "reason": "other_app_in_front",
        "package": SHOP,
        "package_from": "given",
    }
    assert_nothing_sent(fake_adb, android)


def test_another_apps_activity_before_the_key_sends_no_key(device, android, fake_adb):
    android.dump_hooks[2] = lambda: other_activity(android)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert (
        error.message == f"{SHOP} is not the app in front; the paste key was not sent"
    )
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "reason": "other_app_in_front",
        "package": SHOP,
        "package_from": "given",
        "clip_cleared": True,
        "step": "paste",
    }
    assert_no_key(fake_adb, android)
    assert is_cleanup(fake_adb.requests[-1])


def test_another_window_of_the_app_during_the_first_dump_sends_nothing(
    device, android, fake_adb
):
    # A dialog of the same app takes the focus while the screen is dumped, so
    # the dump may not show the window that would get the key.
    def dialog() -> None:
        android.focus_window = ("Dialog", SHOP)

    android.dump_hooks[1] = dialog
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == (
        "the focused field is not the one that was checked; nothing was sent"
    )
    assert error.details["reason"] == "focus_changed"
    assert_nothing_sent(fake_adb, android)


def another_window(android) -> None:
    """A dialog of the same app has the focus; the activity stays."""
    android.focus_window = ("Dialog", SHOP)


def another_activity(android) -> None:
    """Another activity of the same app, in a window of the same title and hash."""
    android.focus_window = (FORM_WINDOW, SHOP)
    change_form(android, component=f"{SHOP}/.Second")


@pytest.mark.parametrize("change", [another_window, another_activity])
def test_the_same_field_behind_another_window_or_activity_gets_no_key(
    device, android, fake_adb, change
):
    # The change is complete before the second check starts, so each read of
    # that check agrees with the others. Only the first check differs.
    android.helper_hook = lambda: change(android)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == (
        "the focused field is not the one that was checked; the paste key was not sent"
    )
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "reason": "focus_changed",
        "package": SHOP,
        "package_from": "given",
        "clip_cleared": True,
        "step": "paste",
    }
    assert_no_key(fake_adb, android)


@pytest.mark.parametrize("change", [another_window, another_activity])
def test_the_text_in_the_same_field_behind_another_window_is_not_verified(
    device, android, change
):
    android.after_paste = lambda: change(android)
    error = paste_error(device)
    assert type(error) is InputFailedError
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "step": "verify",
        "reason": "not_verified",
        "why": "field_changed",
        "sent_length": len(TEXT),
        "length_before": 0,
        "clip_cleared": True,
    }
    # the field itself is the same one, with the expected text
    assert android.screens["main"].elements == (query(TEXT),)


def test_a_window_of_another_android_user_sends_nothing(device, android, fake_adb):
    # The same app, opened in the profile of user 10: its window has the same
    # title and owner package, and an owner uid of that user.
    android.focus_user = 10
    android.focus_owner_uid = 10 * 100_000 + android.uid_of(SHOP)
    window = device.focused_window()
    assert window is not None
    assert (window.owner, window.title, window.user) == (SHOP, FORM_WINDOW, 10)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == f"{SHOP} is not the app in front; nothing was sent"
    assert error.details["reason"] == "other_app_in_front"
    assert_nothing_sent(fake_adb, android)


def test_a_field_that_stops_saying_it_is_no_password_field_gets_no_key(
    device, android, fake_adb
):
    def leave_out() -> None:
        android.omit_attributes = {"password"}

    android.helper_hook = leave_out
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == (
        "the dump does not say that the focused field is not a password field;"
        " the paste key was not sent"
    )
    assert error.details["reason"] == "password_field"
    assert error.details["step"] == "paste"
    assert_no_key(fake_adb, android)


@pytest.mark.parametrize("flag", ["checkable", "focusable"])
def test_a_control_that_changes_only_one_flag_is_a_changed_screen(
    device, android, fake_adb, flag
):
    control = El((10, 200, 300, 260), text="Remember")
    change_form(android, elements=(query(), control))
    android.helper_hook = lambda: change_form(
        android, elements=(query(), replace(control, **{flag: True}))
    )
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.details["reason"] == "screen_changed"
    assert error.details["step"] == "paste"
    assert_no_key(fake_adb, android)


def flash_other_app(android, attempt: int) -> None:
    """Another app covers the form only while dump `attempt` is taken."""
    android.switch_before_dump(attempt, "other")
    android.switch_after_dump(attempt, "main")


def test_a_focused_field_of_another_app_in_the_dump_sends_nothing(
    device, android, fake_adb
):
    flash_other_app(android, 1)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == f"{SHOP} is not the app in front; nothing was sent"
    assert error.details["reason"] == "other_app_in_front"
    assert_nothing_sent(fake_adb, android)


def test_a_focused_field_of_another_app_before_the_key_sends_no_key(
    device, android, fake_adb
):
    flash_other_app(android, 2)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert (
        error.message == f"{SHOP} is not the app in front; the paste key was not sent"
    )
    assert error.details["reason"] == "other_app_in_front"
    assert error.details["step"] == "paste"
    assert_no_key(fake_adb, android)


def test_the_keyboard_appearing_in_the_dump_is_not_a_changed_screen(device, android):
    # The keyboard is open all the time, but only the later dumps contain it,
    # as a window of its own. Only the window that holds the field is compared.
    def keyboard() -> None:
        android.keyboard_in_dump = True

    before = android.render_xml()
    android.helper_hook = keyboard
    device.paste_text(TEXT, package=SHOP)
    assert b"KeyboardView" not in before
    assert b"KeyboardView" in android.render_xml()
    assert android.screens["main"].elements[0].text == TEXT


# --- the connection changed after the helper got the text ---


def assert_connection_changed(error: UiprobeError) -> None:
    assert type(error) is InputFailedError
    assert error.message == (
        "the connection to the device changed after the helper got the text, so"
        " the helper may already have cleared the clipboard; the paste key was"
        " not sent"
    )
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "connection_changed",
        "clip_cleared": True,
    }


def test_a_renumbered_device_gets_no_key(device, android, fake_adb):
    # The device comes back under another number as the helper gets the text.
    # It is proven to be the same one, so the checks go on, but not the key.
    android.text_hook = lambda: renumber(fake_adb, TRANSPORT + 1)
    assert_connection_changed(paste_error(device))
    assert device.repins == ((TRANSPORT, TRANSPORT + 1),)
    assert_no_key(fake_adb, android)
    # Refused before a connection is opened for the key: the only one after
    # the last read is that of the clean-up.
    *opened, cleanup = after_the_last_read(fake_adb)
    assert opened == ["host:devices-l", f"host:transport-id:{TRANSPORT + 1}"]
    assert is_cleanup(cleanup)


def test_a_connection_lost_for_a_moment_before_the_key_sends_no_key(
    device, android, fake_adb
):
    # The connection breaks while the second dump's file is removed. That
    # failure is ignored and the device is found again under its old number.
    def lose_the_next_removal() -> None:
        android.override(re.compile(r"^rm -f \S+/uiprobe-[0-9a-f]+\.xml$"), Reset())

    android.dump_hooks[2] = lose_the_next_removal
    assert_connection_changed(paste_error(device))
    assert (device.reconnects, device.repins) == (1, ())
    assert_no_key(fake_adb, android)
    *opened, cleanup = after_the_last_read(fake_adb)
    assert opened == ["host:devices-l", f"host:transport-id:{TRANSPORT}"]
    assert is_cleanup(cleanup)


def at_the_last_read(android, change) -> None:
    """Run `change` while the device answers the last read before the key.

    After the second dump ``dumpsys window`` is read three times: twice for the
    window with focus and once for the activity.
    """
    reads = []

    def answer(command: str) -> bytes | Reset:
        reads.append(command)
        if len(reads) == 3:
            change()
        return android._shell(command)

    android.dump_hooks[2] = lambda: android.override(
        re.compile(r"^dumpsys window$"), answer
    )


def test_a_device_renumbered_right_before_the_key_gets_no_key(
    device, android, fake_adb
):
    at_the_last_read(android, lambda: renumber(fake_adb, TRANSPORT + 1))
    assert_connection_changed(paste_error(device))
    assert_no_key(fake_adb, android)
    # Only the clean-up follows, once the device is proven to be the same one.
    proof, cleanup = [
        r for r in after_the_last_read(fake_adb) if not r.startswith("host:")
    ]
    assert proof == f"shell:{IDENTITY_COMMAND}"
    assert is_cleanup(cleanup)


@pytest.mark.parametrize(
    "focus",
    [("Overlay", OTHER), ("Dialog", SHOP)],
    ids=["another app", "another window of the app"],
)
def test_a_window_that_takes_the_focus_at_the_last_read_gets_no_key(
    device, android, fake_adb, focus
):
    # The activity in that read is still the right one; the window is not.
    def take_focus() -> None:
        android.focus_window = focus

    at_the_last_read(android, take_focus)
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.message == (
        "the focused field is not the one that was checked; the paste key was not sent"
    )
    assert error.details["reason"] == "focus_changed"
    assert error.details["step"] == "paste"
    assert_no_key(fake_adb, android)


@pytest.mark.parametrize(
    "focus",
    [
        pytest.param(lambda _line: b"mCurrentFocus=null", id="no window"),
        pytest.param(
            lambda line: line.replace(b" u0 ", b" u10 "), id="of another Android user"
        ),
    ],
)
def test_a_last_read_that_tells_another_focus_sends_no_key(
    device, android, fake_adb, focus
):
    reads = []

    def answer(command: str) -> bytes | Reset:
        reads.append(command)
        text = android._shell(command)
        if len(reads) == 3:
            return re.sub(rb"mCurrentFocus=.*", lambda found: focus(found[0]), text)
        return text

    android.dump_hooks[2] = lambda: android.override(
        re.compile(r"^dumpsys window$"), answer
    )
    error = paste_error(device)
    assert type(error) is ElementNotFoundError
    assert error.details["reason"] == "focus_changed"
    assert_no_key(fake_adb, android)


def test_a_number_given_to_another_device_gets_no_key_and_no_clean_up(
    device, android, fake_adb
):
    def give_away() -> None:
        fake_adb.devices[0]["serial"] = "emulator-5556"

    at_the_last_read(android, give_away)
    error = paste_error(device)
    assert type(error) is DeviceNotFoundError
    assert error.message == (
        f"the device is gone, or is not the one that was chosen; {JAR_NOTE}"
    )
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "reason": "device_changed",
        "clip_cleared": True,
        "jar_may_remain": True,
        "step": "paste",
    }
    assert_no_key(fake_adb, android)
    # The listing shows the change, and no connection is opened any more.
    assert after_the_last_read(fake_adb) == ["host:devices-l"]


# --- something happens while the connection of a request is being made ---


def push_is_next(services: Sequence[str]) -> bool:
    """The first check is over and the device was proven once more."""
    return services[-2:] == [READ, f"shell:{IDENTITY_COMMAND}"]


def helper_is_next(services: Sequence[str]) -> bool:
    return services[-1:] == ["sync:"]


def key_is_next(services: Sequence[str]) -> bool:
    """The second check is over: after its dump come the two reads of the
    window, and the read of the activity."""
    dumps = [r for r in services if r.startswith("shell:uiautomator dump ")]
    return len(dumps) == 2 and services[-2:] == [READ, READ]


def cleanup_is_next(services: Sequence[str]) -> bool:
    """The key was sent."""
    return services[-1:] == ["shell:input keyevent KEYCODE_PASTE; echo uiprobe-exit:$?"]


def once_answered(
    fake_adb,
    monkeypatch,
    request: str,
    is_next: Callable[[Sequence[str]], bool],
    act: Callable[[], None],
) -> None:
    """Run `act` once, when the server has answered `request` on the connection
    of the device request that `is_next` finds is due.

    `is_next` gets every request made to the device so far.
    """
    real = adb._send_request
    waiting = [act]

    def send(sock, sent: str) -> str | None:
        answer = real(sock, sent)
        services = [r for r in fake_adb.requests if not r.startswith("host:")]
        if waiting and sent == request and is_next(services):
            waiting.pop()()
        return answer

    monkeypatch.setattr(adb, "_send_request", send)


SELECTED = f"host:transport-id:{TRANSPORT}"


@pytest.fixture
def now(device, monkeypatch) -> list[float]:
    """The time `device` sees; it moves only when a test moves it."""
    time = [1000.0]
    device._clock = lambda: time[0]
    monkeypatch.setattr(stateset_clipboard, "_monotonic", lambda: time[0])
    monkeypatch.setattr(pin, "_monotonic", lambda: time[0])
    return time


def takes(now: list[float], seconds: float) -> Callable[[], None]:
    """A step that takes `seconds`."""

    def wait() -> None:
        now[0] += seconds

    return wait


@pytest.mark.parametrize(
    ("is_next", "step", "files"),
    [(push_is_next, "push", 0), (helper_is_next, "set_clip", 1)],
    ids=["push", "helper"],
)
def test_a_device_selected_after_the_time_limit_gets_no_file_and_no_helper(
    device, android, fake_adb, monkeypatch, now, is_next, step, files
):
    # The limit is 60 seconds. It passes after the last check of the time,
    # while the server selects the device for this request.
    once_answered(fake_adb, monkeypatch, SELECTED, is_next, takes(now, 61.0))
    error = paste_error(device)
    assert type(error) is InputFailedError
    assert error.message == (
        "the paste took longer than its time limit; nothing more was sent"
    )
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "step": step,
        "reason": "deadline",
    }
    assert len(fake_adb.pushes) == fake_adb.requests.count("sync:") == files
    # The text goes only to the input of the helper, which was never started.
    assert not [r for r in fake_adb.requests if r.startswith("exec:CLASSPATH=")]
    assert android.helper_starts == 0
    assert (android.clipboard, android.clipboard_log) == (None, [])
    assert android.inputs == []
    assert is_cleanup(fake_adb.requests[-1])


def assert_key_too_late(error: UiprobeError) -> None:
    assert type(error) is InputFailedError
    assert error.message.endswith("; the paste key was not sent")
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "deadline",
        "clip_cleared": True,
    }


def test_the_time_for_the_key_counts_from_before_the_helper_got_the_text(
    device, android, fake_adb, now
):
    # The helper clears the clipboard some seconds after it got the text, and
    # the key has 10 seconds. A slow "ok" must not start them anew.
    android.text_hook = takes(now, 9.5)
    error = paste_error(device)
    assert_key_too_late(error)
    assert error.message == (
        "too little time is left before the helper clears the clipboard; the"
        " paste key was not sent"
    )
    assert_no_key(fake_adb, android)


def test_the_time_for_the_key_can_run_out_while_the_device_is_selected(
    device, android, fake_adb, monkeypatch, now
):
    # 8 seconds for the helper and 2 for the selection are the whole 10. The
    # dump is 2 seconds old then, which alone would be fresh enough.
    android.text_hook = takes(now, 8.0)
    once_answered(fake_adb, monkeypatch, SELECTED, key_is_next, takes(now, 2.0))
    assert_key_too_late(paste_error(device))
    assert_no_key(fake_adb, android)


def test_the_whole_time_limit_can_run_out_while_the_device_is_selected(
    device, android, fake_adb, monkeypatch, now
):
    # The first dump takes 50.5 of the 60 seconds, the helper 7 and the
    # selection for the key 2.5. That is 9.5 of the 10 seconds since the helper
    # got the text and 2.5 of the 3 since the second dump, so neither of those
    # two limits is reached.
    android.dump_hooks[1] = takes(now, 50.5)
    android.text_hook = takes(now, 7.0)
    once_answered(fake_adb, monkeypatch, SELECTED, key_is_next, takes(now, 2.5))
    assert_key_too_late(paste_error(device))
    assert_no_key(fake_adb, android)


def reads_elsewhere(device, android, *, again: bool) -> Callable[[], None]:
    """Another thread reads through the same `device`, and the read fails.

    With `again` it reads once more, which proves the device to be the same
    one. The step ends when the thread has ended.
    """

    def read() -> None:
        broken = [Reset()]
        android.override(
            re.compile(r"^dumpsys window$"),
            lambda command: broken.pop() if broken else android._shell(command),
        )
        with contextlib.suppress(UiprobeError):
            device.foreground()
        assert broken == []
        if again:
            assert device.foreground() == SHOP

    def run() -> None:
        thread = threading.Thread(target=read)
        thread.start()
        thread.join()

    return run


@pytest.mark.parametrize(
    ("request_answered", "again"),
    [("host:devices-l", True), (SELECTED, False)],
    ids=["before the device is selected", "after the device is selected"],
)
def test_a_connection_lost_in_another_thread_stops_the_key(
    device, android, fake_adb, monkeypatch, request_answered, again
):
    # The last check on the key's own connection: the state of the connection
    # must be the one of when the helper got the text. A device proven again
    # in between is not enough, and neither is the check of a moment ago.
    act = reads_elsewhere(device, android, again=again)
    once_answered(fake_adb, monkeypatch, request_answered, key_is_next, act)
    assert_connection_changed(paste_error(device))
    assert_no_key(fake_adb, android)
    assert is_cleanup(fake_adb.requests[-1])


def test_the_clean_up_is_not_sent_when_the_connection_changes_under_it(
    device, android, fake_adb, monkeypatch
):
    android.helper_keeps_jar = True
    read = reads_elsewhere(device, android, again=False)
    made = []

    def act() -> None:
        read()
        made.append(len(fake_adb.requests))

    once_answered(fake_adb, monkeypatch, SELECTED, cleanup_is_next, act)
    result = device.paste_text(TEXT, package=SHOP)
    # The device was selected for the clean-up, and then nothing was asked on
    # that connection: the next request opens another one.
    assert fake_adb.requests[made[0]] == "host:devices-l"
    assert result == (False, SHOP)  # pasted, and the file may still be there
    assert not [r for r in fake_adb.requests if is_cleanup(r)]
    assert DEVICE_JAR in android._files


# --- Ctrl+C while the clean-up waits for the helper ---


def interrupt_reads(monkeypatch, *which: int) -> None:
    """Press Ctrl+C during these reads of the helper's output (1 is the first)."""
    real = adb.ExecStream.read_line
    reads = []

    def read_line(self, timeout=None):
        reads.append(timeout)
        if len(reads) in which:
            raise KeyboardInterrupt
        return real(self, timeout)

    monkeypatch.setattr(adb.ExecStream, "read_line", read_line)


@pytest.mark.parametrize("interrupted", [(2,), (1, 2)], ids=["once", "twice"])
def test_ctrl_c_in_the_clean_up_still_removes_the_helpers_file(
    device, android, fake_adb, monkeypatch, interrupted
):
    # Once: the paste was refused before the key, and Ctrl+C comes while the
    # helper is asked to clear. Twice: the first one stopped the paste itself.
    android.helper_keeps_jar = True
    android.dump_hooks[2] = lambda: other_activity(android)
    interrupt_reads(monkeypatch, *interrupted)
    with pytest.raises(PasteInterrupted) as caught:
        device.paste_text(TEXT, package=SHOP)
    assert "jar_may_remain" not in caught.value.details
    assert caught.value.details["clip_may_hold_text"] is True  # no "cleared" seen
    assert [r for r in fake_adb.requests if is_cleanup(r)] == fake_adb.requests[-1:]
    assert DEVICE_JAR not in android._files
    assert android.inputs == []


# --- the device's answer to the key, and the field after it ---


def test_a_key_that_prints_an_error_and_exits_with_0_is_no_success(
    device, android, fake_adb
):
    android.answer_input(status=0, output="Error: words of the device\n")
    error = paste_error(device)
    assert type(error) is InputFailedError
    assert error.message == "the device did not report that the paste key was sent"
    assert error.details == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "unexpected_output",
        "clip_cleared": True,
    }
    assert [i.args for i in android.inputs] == [("KEYCODE_PASTE",)]  # not repeated
    assert is_cleanup(fake_adb.requests[-1])


def test_a_placeholder_replaced_in_a_field_selected_after_the_key_is_not_verified(
    device, android
):
    # The same paste into a field that is not selected afterwards is a success:
    # the text took the place of the placeholder. A selected field may have
    # held the word as real text, so the earlier text is not known.
    change_form(android, elements=(query("Search", hint="Search"),))

    def select() -> None:
        (field,) = android.screens["main"].elements
        change_form(android, elements=(replace(field, selected=True),))

    android.after_paste = select
    error = paste_error(device)
    assert type(error) is InputFailedError
    assert error.details == not_verified("hint_ambiguous", "Search", TEXT, TEXT)
    (field,) = android.screens["main"].elements
    assert (field.text, field.selected) == (TEXT, True)


# --- texts that are too long to search for every explanation ---


def verdict(fake_adb, before: str, sent: str, after: str) -> dict[str, object]:
    """The details of a paste of `sent` that turned `before` into `after`."""
    android = make_android(fake_adb, before)
    android.paste_transform = lambda _old, _clip: after
    error = paste_error(Device(adb_server=fake_adb.address), sent)
    assert type(error) is InputFailedError
    assert [i.args for i in android.inputs] == [("KEYCODE_PASTE",)]
    assert android.screens["main"].elements[0].text == after
    return error.details


def differs(before: str, sent: str, after: str) -> dict[str, object]:
    return {
        "command": "type",
        "via": "clipboard",
        "step": "verify",
        "reason": "text_differs",
        "sent_length": len(sent),
        "length_before": len(before),
        "length_after": len(after),
        "clip_cleared": True,
    }


def not_verified(why: str, before: str, sent: str, after: str) -> dict[str, object]:
    return {
        **differs(before, sent, after),
        "reason": "not_verified",
        "why": why,
    }


def test_the_most_places_searched_for_a_replaced_selection_are_certain(fake_adb):
    # The limit of 200,000 is on the length of the equal start plus one, times
    # that of the equal end plus one. Here both are the whole text, so that is
    # 447 x 447 = 199,809, just under it.
    text = "a" * 446
    assert verdict(fake_adb, text, "#", text) == differs(text, "#", text)


def test_a_text_with_too_many_places_for_a_selection_is_not_verified(fake_adb):
    # 448 x 448 = 200,704 is over the limit: a replaced selection is not ruled out.
    text = "a" * 447
    assert verdict(fake_adb, text, "#", text) == not_verified(
        "selection_replaced", text, "#", text
    )


LONG = "x" * 41  # one more character than the search of every join takes
DECOMPOSED = "e\N{COMBINING ACUTE ACCENT}"


@pytest.mark.parametrize(
    ("before", "sent", "after"),
    [
        pytest.param(LONG + DECOMPOSED, "abc", "y", id="the text before"),
        pytest.param(LONG, DECOMPOSED, LONG, id="the pasted text"),
        pytest.param(LONG, "abc", LONG + DECOMPOSED, id="the text after"),
    ],
)
def test_a_long_text_that_is_not_in_normal_form_is_not_verified(
    fake_adb, before, sent, after
):
    assert verdict(fake_adb, before, sent, after) == not_verified(
        "normalisation", before, sent, after
    )


def test_a_long_text_in_normal_form_is_certain(fake_adb):
    composed = "\N{LATIN SMALL LETTER E WITH ACUTE}"
    assert verdict(fake_adb, LONG, composed, LONG) == differs(LONG, composed, LONG)


def test_the_longest_text_tried_in_its_normal_forms_is_certain(fake_adb):
    before = "x" * 4000
    assert verdict(fake_adb, before, "abc", "y") == differs(before, "abc", "y")


def test_a_text_too_long_for_the_normal_forms_is_not_verified(fake_adb):
    before = "x" * 4001
    assert verdict(fake_adb, before, "abc", "y") == not_verified(
        "normalisation", before, "abc", "y"
    )
