"""An error of a pressing run without texts shows no text of the device.

With ``--no-record-text`` (or ``record_text = false``) an error keeps its code,
its exit status, the keys of its details and uiprobe's own words. What the
device or the adb server sent is hidden, whatever its form in the message:
escaped, cut, or in part. Each way that such text takes is tried through the
command line, and first with recording on, to see that the text does come.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest

from adbwire.errors import AdbError, DeviceNotFoundError, DeviceOfflineError
from tests.fake_device import FakeAndroid
from uicrawl import cli
from uicrawl.cli import crawl_press
from uicrawl.errors import NotEmulatorError
from uicrawl.settings import SETTINGS_FILE, render_default_settings
from uiprobe.errors import AdbServerUnavailableError, DumpError, LaunchFailedError

from .crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer

HIDDEN = "(device text not shown: record_text = false)"
MARKER = "MARKER"
TEXTS = {
    "short": "MARKER one",
    "line feed at the end": "MARKER one\n",
    "two lines": "MARKER one\nMARKER two",
    "control characters": "MARKER \x1b[31mred\x07 \u202eback",
    "over 1000 characters": "MARKER " + "MARKER" * 200,
    "words of the message": "MARKER; its output: 'MARKER'; the output began 'MARKER'",
}


@pytest.fixture(autouse=True)
def _here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crawl_press, "_press_settle", lambda _args: 0.0)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, wheel=True
    )


def refuse_the_list(server: FakeAdbServer, _android: FakeAndroid, text: str) -> None:
    server.fail_request("host:devices-l", text)


def refuse_the_device(server: FakeAdbServer, _android: FakeAndroid, text: str) -> None:
    for request in (f"host:transport-id:{TRANSPORT}", f"host:transport:{SERIAL}"):
        server.fail_request(request, text)


def refuse_as_offline(server: FakeAdbServer, android: FakeAndroid, text: str) -> None:
    refuse_the_device(server, android, f"device offline {text}")


def once_the_app_shows(android: FakeAndroid, script: Callable[[], None]) -> None:
    show = android.show

    def showing(name: str) -> None:
        show(name)
        if name == "main":
            script()

    android.show = showing


def refuse_later(server: FakeAdbServer, android: FakeAndroid, text: str) -> None:
    once_the_app_shows(android, lambda: refuse_the_device(server, android, text))


def answer(command: str) -> Callable[[FakeAdbServer, FakeAndroid, str], None]:
    def script(_server: FakeAdbServer, android: FakeAndroid, text: str) -> None:
        reply = f"{text}\nuiprobe-exit:1\n".encode()
        android.override(re.compile(re.escape(command)), reply)

    return script


def answer_a_tap(_server: FakeAdbServer, android: FakeAndroid, text: str) -> None:
    once_the_app_shows(
        android, lambda: android.answer_input(status=1, output=f"{text}\n")
    )


# How the text comes, and the code and exit status of the error.
WAYS: dict[str, tuple[Callable[[FakeAdbServer, FakeAndroid, str], None], str, int]] = {
    "the list is refused": (refuse_the_list, "adb_error", 10),
    "the device is refused": (refuse_the_device, "adb_error", 10),
    "the device is refused as offline": (refuse_as_offline, "device_offline", 5),
    "a request of the run is refused": (refuse_later, "adb_error", 10),
    "the launcher": (answer("cmd package resolve-activity"), "launch_failed", 15),
    "the stop": (answer("am force-stop"), "launch_failed", 15),
    "the start": (answer("am start"), "launch_failed", 15),
    "a tap": (answer_a_tap, "input_failed", 14),
}


def press(
    server: FakeAdbServer, capsys: pytest.CaptureFixture[str], *argv: str
) -> tuple[int, str]:
    code = cli.run(["--adb-server", server.address, "crawl", SHOP, "--press", *argv])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def error_in(output: str) -> dict[str, object]:
    (line,) = [x for x in output.splitlines() if x.startswith('{"schema"')]
    return json.loads(line)["error"]


@pytest.mark.parametrize("form", [[], ["--json"]], ids=["text", "json"])
@pytest.mark.parametrize("text", TEXTS.values(), ids=TEXTS)
@pytest.mark.parametrize("way", WAYS)
def test_no_text_of_the_device_is_shown(
    fake_adb, android, capsys, tmp_path, way, text, form
) -> None:
    script, code, status = WAYS[way]
    script(fake_adb, android, text)
    out = tmp_path / "run"
    got, output = press(fake_adb, capsys, "--out", str(out), "--no-record-text", *form)
    assert got == status
    assert MARKER not in output
    assert MARKER.encode().hex() not in output
    for path in out.rglob("*"):
        assert path.is_dir() or MARKER not in path.read_text(encoding="utf-8")
    if form:
        assert error_in(output)["code"] == code
    else:
        assert "uicrawl: error: " in output


@pytest.mark.parametrize("way", WAYS)
def test_the_same_error_with_texts_recorded_does_show_it(
    fake_adb, android, capsys, tmp_path, way
) -> None:
    script, code, status = WAYS[way]
    script(fake_adb, android, TEXTS["short"])
    got, output = press(fake_adb, capsys, "--out", str(tmp_path / "run"), "--json")
    assert got == status
    error = error_in(output)
    assert error["code"] == code
    assert MARKER in json.dumps(error)


@pytest.mark.usefixtures("android")
def test_an_unknown_status_is_hidden_as_hex_too(fake_adb, capsys, tmp_path) -> None:
    fake_adb.send_raw("host:devices-l", b"MARK")
    argv = ["--out", str(tmp_path / "run"), "--json"]
    _, shown = press(fake_adb, capsys, *argv)
    assert b"MARK".hex() in shown
    code, output = press(fake_adb, capsys, *argv, "--no-record-text")
    assert code == 10
    assert b"MARK".hex() not in output
    assert error_in(output)["details"] == {
        "request": "host:devices-l",
        "status": HIDDEN,
    }


def test_a_state_that_is_a_sentence_is_hidden(fake_adb, capsys, tmp_path) -> None:
    fake_adb.add_device(SERIAL, state="no permissions MARKER", transport_id=TRANSPORT)
    argv = ["--out", str(tmp_path / "run"), "--json"]
    _, shown = press(fake_adb, capsys, *argv)
    assert MARKER in shown
    code, output = press(fake_adb, capsys, *argv, "--no-record-text")
    assert code == 5
    error = error_in(output)
    assert error["message"] == (f"no device is ready: {SERIAL} cannot be used {HIDDEN}")
    assert error["details"] == {"devices": [{"serial": SERIAL, "state": HIDDEN}]}


@pytest.mark.parametrize("form", [[], ["--json"]], ids=["text", "json"])
def test_the_devices_that_are_not_ready_are_named(
    fake_adb, capsys, tmp_path, form
) -> None:
    fake_adb.add_device("one", state="offline")
    fake_adb.add_device("two", state="unauthorized")
    code, output = press(
        fake_adb, capsys, "--out", str(tmp_path / "run"), "--no-record-text", *form
    )
    assert code == 5
    message = "no device is ready: two is unauthorized, one is offline"
    if form:
        assert error_in(output)["message"] == message
    else:
        assert output == f"uicrawl: error: {message}\n"


def test_only_the_first_of_many_devices_are_named() -> None:
    states = ["offline", "no permissions MARKER", "recovery", "offline", "unauthorized"]
    devices = [{"serial": f"s\n{n}", "state": s} for n, s in enumerate(states)]
    error = DeviceOfflineError("MARKER", details={"devices": devices})
    crawl_press._hide_device_text(error)
    assert error.message == (
        "no device is ready: s\\n4 is unauthorized, s\\n0 is offline,"
        f" s\\n1 cannot be used, and 2 more {HIDDEN}"
    )


@pytest.mark.parametrize("devices", [[], "MARKER", ["MARKER"], [{"state": "offline"}]])
def test_a_list_of_devices_of_another_form_gives_the_general_sentence(devices) -> None:
    error = DeviceOfflineError("MARKER", details={"devices": devices})
    crawl_press._hide_device_text(error)
    assert error.message == f"the device is offline or cannot be used {HIDDEN}"


# Without a transport id, and without a readable fingerprint, no pin can be made.
NO_NUMBER = (
    f"adb reported no transport id for {SERIAL}, so the requests cannot be kept on"
    " the device that was chosen"
)
NO_FINGERPRINT = (
    f"the identity of {SERIAL} (ro.build.fingerprint) could not be read, so the"
    " device cannot be told apart later"
)


def test_a_device_without_a_transport_id_is_explained(
    fake_adb, capsys, tmp_path
) -> None:
    fake_adb.add_device(SERIAL)
    argv = ["--out", str(tmp_path / "run"), "--no-record-text"]
    code, output = press(fake_adb, capsys, *argv)
    assert (code, output) == (10, f"uicrawl: error: {NO_NUMBER}\n")


def test_an_unreadable_fingerprint_is_explained(
    fake_adb, android, capsys, tmp_path
) -> None:
    android.override(re.compile("ro.build.fingerprint"), b"MARKER\n")
    argv = ["--out", str(tmp_path / "run"), "--no-record-text"]
    code, output = press(fake_adb, capsys, *argv)
    assert (code, output) == (10, f"uicrawl: error: {NO_FINGERPRINT}\n")


@pytest.mark.parametrize("message", [NO_NUMBER, NO_FINGERPRINT])
def test_only_the_whole_message_of_a_pin_is_shown(message) -> None:
    general = f"a request to the adb server or the device failed {HIDDEN}"
    for other, serial in (
        (f"{message}: MARKER", SERIAL),
        (f"MARKER {message}", SERIAL),
        (f"{message}\n", SERIAL),
        (message.replace(SERIAL, "MARKER"), SERIAL),
        (message, "another"),
    ):
        error = AdbError(other, details={"serial": serial})
        crawl_press._hide_device_text(error)
        assert error.message == general, other


# Forms that adbwire may give the text in a message, today's or not.
FORMS = {
    "as it came": lambda text: f"adb server refused the request: {text}",
    "escaped": lambda text: f"adb server refused the request: {ascii(text)[1:-1]}",
    "cut": lambda text: f"adb server refused the request: {text[:9]}",
    "in other words": lambda text: f"refused by the server ({text})",
    "after its own text": lambda text: f"{text}: adb server refused the request: no",
    "spaced": lambda text: "the server said " + " ".join(text),
}


@pytest.mark.parametrize("form", FORMS)
def test_the_form_of_the_text_in_the_message_does_not_matter(form) -> None:
    text = "MARKER\none"
    error = AdbError(FORMS[form](text), details={"message": text})
    crawl_press._hide_device_text(error)
    assert error.message in (
        f"adb server refused the request: {HIDDEN}",
        f"a request to the adb server or the device failed {HIDDEN}",
    )
    assert str(error) == error.message
    assert error.details == {"message": HIDDEN}


def test_a_detail_that_is_not_known_is_hidden_and_its_structure_kept() -> None:
    error = AdbError(
        "MARKER",
        details={
            "new": MARKER,
            "count": 3,
            "ready": True,
            "nothing": None,
            "empty": "",
            "nested": [{"serial": "s", "said": MARKER}, (MARKER, 1)],
            "reason": "MARKER is what the device said",
            "state": MARKER,
            "foreground": "MARKER is in front",
            "activity": "MARKER and more",
        },
    )
    crawl_press._hide_device_text(error)
    assert error.details == {
        "new": HIDDEN,
        "count": 3,
        "ready": True,
        "nothing": None,
        "empty": "",
        "nested": [{"serial": "s", "said": HIDDEN}, [HIDDEN, 1]],
        "reason": HIDDEN,
        "state": HIDDEN,
        "foreground": HIDDEN,
        "activity": HIDDEN,
    }


# Each key whose text stays, and why no text of a device's screen or reply is there.
KEPT = {
    "address": "the address of the adb server that was chosen",
    "command": "the name of the command that uiprobe sent",
    "out": "the run folder",
    "package": "the package that was given; package names stay",
    "path": "a path on this computer",
    "request": "what was asked of the adb server, not its answer",
    "serial": "the device, which the plan names too",
    "serials": "the same, of several devices",
    "stage": "uiprobe's word for the part of a request",
    "why": "uiprobe's word for why nothing was sent",
}


def test_the_keys_that_stay_are_these() -> None:
    assert set(KEPT) == crawl_press._KEPT_DETAILS
    details: dict[str, object] = dict.fromkeys(KEPT, "x")
    error = AdbError("MARKER", details=details)
    crawl_press._hide_device_text(error)
    assert error.details == details


@pytest.mark.parametrize(
    "error",
    [
        DeviceNotFoundError(
            "the transport pinned for s (3) does not lead to that device any more",
            details={"serial": "s", "reason": "device_changed"},
        ),
        AdbError(
            "timed out waiting for the adb server",
            details={"reason": "timeout", "stage": "output", "timeout_seconds": 10.0},
        ),
        NotEmulatorError(
            "s could not be shown to be an emulator",
            details={"serial": "s", "reason": "unreadable", "error": "adb_error"},
        ),
        AdbServerUnavailableError(
            "adb server is unavailable at tcp:127.0.0.1:5037",
            details={
                "address": "tcp:127.0.0.1:5037",
                "reason": "adb start-server could not run: no such file",
                "start_output": "cannot bind",
            },
        ),
        LaunchFailedError(
            "am force-stop --user current p did not report success",
            details={"package": "p", "reason": "stop_failed", "exit_status": 1},
        ),
    ],
    ids=lambda error: error.code,
)
def test_an_error_of_uiprobes_own_words_stays(error) -> None:
    message, details = error.message, dict(error.details)
    crawl_press._hide_device_text(error)
    assert (error.message, error.details) == (message, details)


def test_the_words_before_the_text_stay() -> None:
    launch = LaunchFailedError(
        f"am start of {SHOP} reported an error; its output: 'MARKER; its output: 'x''",
        details={"package": SHOP, "reason": "start_failed", "output": MARKER},
    )
    crawl_press._hide_device_text(launch)
    assert launch.message == (
        f"am start of {SHOP} reported an error; its output: '{HIDDEN}'"
    )
    parse = DumpError("UI dump is not well-formed XML", details={"reason": "a: b"})
    crawl_press._hide_device_text(parse)
    assert parse.message == f"the screen could not be read {HIDDEN}"
    offline = DeviceOfflineError(
        "device 's' is MARKER", details={"serial": "s", "state": "offline"}
    )
    crawl_press._hide_device_text(offline)
    assert offline.message == f"device 's' is offline or cannot be used {HIDDEN}"
    assert offline.details == {"serial": "s", "state": "offline"}
