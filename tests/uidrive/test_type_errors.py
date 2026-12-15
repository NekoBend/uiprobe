"""Tests for how `Device.type_text` and ``uidrive type`` report a failure.

An error of typing says which piece it stopped at and whether that piece can
have been typed, and never holds the text. The clipboard route reports a device
that cannot be chosen in fixed words, without its serial.
"""

from __future__ import annotations

import json
import re
import sys

import pytest

from tests.adbwire.fake_adb_server import Fail, Reset
from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device, cli
from uidrive.text import (
    TYPE_PIECE_SIZE,
    TextNotTypedError,
    _check_clipboard_text,
    _check_text,
)
from uiprobe.errors import (
    AdbError,
    AdbServerUnavailableError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
    UiprobeError,
)

SERIAL = "emulator-5554"
TRANSPORT = 7
SHOP = "com.example.shop"
TEXT = "open sesame"


@pytest.fixture
def android(fake_adb) -> FakeAndroid:
    field = El(
        (10, 100, 300, 160),
        cls="android.widget.EditText",
        focusable=True,
        focused=True,
    )
    return FakeAndroid(
        fake_adb,
        SERIAL,
        (Screen("main", f"{SHOP}/.Main", (field,)),),
        start="main",
        clipboard=True,
        transport_id=TRANSPORT,
    )


@pytest.fixture
def device(android, fake_adb) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def typing_error(device, text: str) -> UiprobeError:
    """The error of typing `text`; it chains to nothing that could hold it."""
    with pytest.raises(UiprobeError) as caught:
        device.type_text(text)
    error = caught.value
    assert error.__cause__ is None
    assert error.__context__ is None
    return error


def run_cli(capsys, fake_adb, *argv: str) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


# --- typing that stops on an adb error ---


def gone(fake_adb) -> None:
    fake_adb.devices.clear()


def offline(fake_adb) -> None:
    fake_adb.devices[0]["state"] = "offline"


def unauthorized(fake_adb) -> None:
    fake_adb.devices[0]["state"] = "unauthorized"


def server_stopped(fake_adb) -> None:
    fake_adb.stop()


def request_refused(fake_adb) -> None:
    fake_adb.on_shell(SERIAL, re.compile("^input text "), Fail(TEXT), first=True)


def connection_reset(fake_adb) -> None:
    fake_adb.on_shell(SERIAL, re.compile("^input text "), Reset(), first=True)


@pytest.mark.parametrize(
    ("break_it", "kind", "words", "written"),
    [
        (gone, DeviceNotFoundError, "the device is gone", 0),
        (offline, DeviceOfflineError, "the device is offline", 0),
        (
            unauthorized,
            DeviceUnauthorizedError,
            "the device has not authorized this computer",
            0,
        ),
        (
            server_stopped,
            AdbServerUnavailableError,
            "the adb server cannot be reached",
            0,
        ),
        (request_refused, AdbError, "the adb request failed", 1),
        (connection_reset, AdbError, "the adb request failed", 1),
    ],
    ids=["gone", "offline", "unauthorized", "server stopped", "refused", "reset"],
)
def test_an_adb_error_stops_typing_in_fixed_words(
    device, android, fake_adb, connections, break_it, kind, words, written
):
    break_it(fake_adb)
    connections.clear()
    error = typing_error(device, TEXT)
    # One try, whether or not it got as far as the request: a second one could
    # type the text twice.
    assert len(connections) == 1
    typed = [r for r in fake_adb.requests if r.startswith("shell:input text ")]
    assert typed == [f"shell:input text '{TEXT}'; echo uiprobe-exit:$?"] * written
    assert type(error) is kind
    assert error.message == str(error)
    assert error.message == (
        f"typing stopped at piece 1 of 1 ({words}); 0 earlier pieces were"
        " reported typed, and piece 1 may have been typed in part or in full"
    )
    assert error.details == {
        "command": "type",
        "request": "shell:input text <text omitted>",
        "piece": 1,
        "pieces": 1,
        "pieces_done": 0,
    }
    assert android.inputs == []


@pytest.mark.parametrize(
    ("done", "earlier"),
    [
        (0, "0 earlier pieces were"),
        (1, "1 earlier piece was"),
        (2, "2 earlier pieces were"),
    ],
    ids=["first", "second", "third"],
)
def test_a_piece_held_back_for_a_new_proof_is_reported_as_not_sent(
    device, android, fake_adb, done, earlier
):
    # The adb server gives the pinned device another number after `done`
    # pieces. An input does not follow it there: the device has to be read,
    # and so proven to be the same one, first.
    device.pin_transport()
    typed = []

    def renumber() -> None:
        fake_adb.devices[0]["transport_id"] = TRANSPORT + 1

    def answer(command: str) -> bytes:
        typed.append(command)
        if len(typed) == done:
            renumber()
        return android._shell(command)

    android.override(re.compile("^input text "), answer)
    if done == 0:
        renumber()
    pieces = ["a" * TYPE_PIECE_SIZE, "b" * TYPE_PIECE_SIZE, "c"]
    error = typing_error(device, "".join(pieces))
    assert type(error) is DeviceNotFoundError
    assert error.message == (
        f"typing stopped at piece {done + 1} of 3 (the device has to be proven"
        f" again); {earlier} reported typed, and piece {done + 1} was not sent"
    )
    assert error.details == {
        "command": "type",
        "request": "shell:input text <text omitted>",
        "piece": done + 1,
        "pieces": 3,
        "pieces_done": done,
        "reason": "pin_not_proven",
    }
    assert [i.args for i in android.inputs] == [("text", p) for p in pieces[:done]]


# --- the checks of the text itself ---


class Sly(str):
    """Text that shows other words in every method than the ones it holds."""

    __slots__ = ()

    def __str__(self) -> str:
        return "shown"

    def __iter__(self):
        return iter("shown")

    def __len__(self) -> int:
        return len("shown")

    def __getitem__(self, key):
        return "shown"[key]

    def __add__(self, other):
        return "shown" + other

    def encode(self, *_args, **_kwargs) -> bytes:
        return b"shown"

    def split(self, *_args, **_kwargs):
        return ["shown"]


def test_typing_sends_what_a_str_subclass_holds(device, android):
    device.type_text(Sly(TEXT))
    assert [i.args for i in android.inputs] == [("text", TEXT)]


def test_pasting_sends_what_a_str_subclass_holds(device, android):
    # The result is also judged by that text: it is a success.
    assert device.paste_text(Sly(TEXT), package=SHOP) == (True, SHOP)
    assert android.screens["main"].elements[0].text == TEXT


def test_a_str_subclass_cannot_hide_a_character_that_is_refused(device, fake_adb):
    before = list(fake_adb.requests)
    with pytest.raises(TextNotTypedError) as typed:
        device.type_text(Sly("ab\n"))
    with pytest.raises(TextNotTypedError) as pasted:
        device.paste_text(Sly("ab\n"), package=SHOP)
    newline = {"character": "U+000A", "escaped": "'\\n'", "position": 2}
    assert typed.value.details == pasted.value.details == newline
    assert fake_adb.requests == before


@pytest.mark.parametrize("check", [_check_text, _check_clipboard_text])
def test_a_str_subclass_is_refused_by_the_checks_themselves(check):
    # `type_text` and `paste_text` make the text a plain str first, so only a
    # direct call gets here.
    with pytest.raises(TypeError) as caught:
        check(Sly("abc"))
    assert str(caught.value) == "text must be a plain str, not Sly"
    assert check("abc") == "abc"


# --- whether the device takes a wheel scroll ---


def test_a_failed_read_of_the_input_usage_means_no_wheel(device, android):
    android.input_usage = FakeAndroid.USAGE_WHEEL
    assert device._wheel_supported() is True
    android.override(re.compile("^input$"), Fail("closed"))
    assert device._wheel_supported() is False
    assert android.inputs == []


def test_a_lost_device_is_not_taken_for_one_without_a_wheel(device, fake_adb):
    offline(fake_adb)
    with pytest.raises(DeviceOfflineError):
        device._wheel_supported()


# --- the command line ---


@pytest.mark.usefixtures("android")
def test_text_from_a_missing_standard_input_is_a_usage_error(
    fake_adb, capsys, monkeypatch
):
    # A program started without a console (pythonw on Windows) has no stdin.
    monkeypatch.setattr(sys, "stdin", None)
    code, out, err = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "clipboard", "--text-stdin"
    )
    assert (code, err) == (2, "")
    error = json.loads(out)["error"]
    assert error["code"] == "usage_error"
    assert error["message"] == "--text-stdin needs standard input, and there is none"
    assert fake_adb.requests == []


def second_device(fake_adb) -> None:
    fake_adb.add_device("emulator-5556", transport_id=TRANSPORT + 1)


def listing_refused(fake_adb) -> None:
    fake_adb.fail_request("host:devices-l", f"no listing for {SERIAL}")


@pytest.mark.parametrize(
    ("break_it", "exit_code", "code", "message"),
    [
        (
            gone,
            4,
            "device_not_found",
            "the device is gone, or is not the one that was chosen",
        ),
        (offline, 5, "device_offline", "the device is offline"),
        (
            unauthorized,
            5,
            "device_unauthorized",
            "the device has not authorized this computer",
        ),
        (
            second_device,
            4,
            "multiple_devices",
            "more than one device is connected; choose one with -s",
        ),
        (listing_refused, 10, "adb_error", "the adb request failed"),
    ],
    ids=["gone", "offline", "unauthorized", "several", "refused"],
)
def test_the_clipboard_route_names_no_device_it_cannot_choose(
    android, fake_adb, capsys, break_it, exit_code, code, message
):
    break_it(fake_adb)
    status, out, err = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "clipboard", TEXT
    )
    assert (status, err) == (exit_code, "")
    assert json.loads(out)["error"] == {
        "code": code,
        "message": message,
        "details": {"command": "type", "via": "clipboard"},
    }
    assert fake_adb.requests == ["host:devices-l"]
    assert android.inputs == []


def test_plain_typing_names_the_device_it_cannot_choose(android, fake_adb, capsys):
    offline(fake_adb)
    status, out, err = run_cli(capsys, fake_adb, "--json", "-s", SERIAL, "type", TEXT)
    assert (status, err) == (5, "")
    assert json.loads(out)["error"] == {
        "code": "device_offline",
        "message": f"device '{SERIAL}' is offline",
        "details": {"serial": SERIAL, "state": "offline"},
    }
    assert fake_adb.requests == ["host:devices-l"]
    assert android.inputs == []
