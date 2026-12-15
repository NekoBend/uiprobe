"""Tests for where `Device.paste_text` stops, and for a verdict it leaves open.

The paste key must not be sent when the app, the window or the connection
changed after the checks, or when the time ran out; and a field whose text does
not settle whether the paste worked is reported as not verified. Every device
is a strict `FakeAndroid`, which refuses any command the route does not need.
"""

from __future__ import annotations

import re

import pytest

from adbguest.clipjar import DEVICE_JAR
from adbwire import pin
from adbwire.adb import AdbClient
from adbwire.errors import InputFailedError
from adbwire.select import IDENTITY_COMMAND
from stateset import clipboard as stateset_clipboard
from tests.adbwire.fake_adb_server import Reset
from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device
from uiprobe.errors import (
    DeviceNotFoundError,
    ElementNotFoundError,
    UiprobeError,
)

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


def query(text: str = "", *, rid: str = f"{SHOP}:id/query") -> El:
    return El(
        (10, 100, 300, 160), text=text, rid=rid, cls=EDIT, focusable=True, focused=True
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


def test_the_keyboard_opening_is_not_a_changed_screen(device, android):
    # The keyboard is a window of its own in the dump. Only the window that
    # holds the field is compared before the key.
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


# --- the time limit passed while a connection was being made ---


@pytest.mark.parametrize(
    ("service", "step", "files"), [("sync:", "push", 0), ("exec:", "set_clip", 1)]
)
def test_a_connection_made_after_the_time_limit_sends_nothing_on_it(
    device, android, fake_adb, monkeypatch, service, step, files
):
    now = [1000.0]
    device._clock = lambda: now[0]
    monkeypatch.setattr(stateset_clipboard, "_monotonic", lambda: now[0])
    monkeypatch.setattr(pin, "_monotonic", lambda: now[0])
    real = AdbClient._open_service

    def slow(self, serial, request, transport_id, before_send):
        if request.startswith(service):
            now[0] += 61.0  # selecting the device took longer than the limit
        return real(self, serial, request, transport_id, before_send)

    monkeypatch.setattr(AdbClient, "_open_service", slow)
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
    assert android.helper_starts == 0
    assert android.clipboard is None
    assert android.inputs == []
    assert TEXT.encode() not in b"".join(fake_adb.wire)
    assert is_cleanup(fake_adb.requests[-1])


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


def test_the_longest_text_searched_for_a_replaced_selection_is_certain(fake_adb):
    text = "a" * 446  # 447 x 447 places to try, just under the limit of 200,000
    assert verdict(fake_adb, text, "#", text) == differs(text, "#", text)


def test_a_text_with_too_many_places_for_a_selection_is_not_verified(fake_adb):
    text = "a" * 447  # 448 x 448 places: a replaced selection is not ruled out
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
