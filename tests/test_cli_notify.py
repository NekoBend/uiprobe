"""Tests for ``uiprobe crawl --press`` when a run stops and needs a person: the
stderr line (BEL only on a terminal), ``--notify-device`` and ``[notify]
device`` (fake adb server and fake device), ``--notify-desktop`` and
``[notify] desktop`` (a fake `uicrawl.desktop.notify`: no process starts)."""

from __future__ import annotations

import dataclasses
import functools
import io
import json
import sys
from typing import TYPE_CHECKING, NoReturn

import pytest

from tests.crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT
from tests.fake_device import FakeAndroid
from uicrawl import desktop
from uicrawl.crawl_driver.person import NOT_STARTED
from uicrawl.settings import (
    SETTINGS_FILE,
    SettingsError,
    load_settings,
    render_default_settings,
)
from uiprobe import cli
from uiprobe.cli import crawl_press
from uiprobe.device import Device
from uiprobe.device.select import IDENTITY_COMMAND
from uiprobe.errors import AdbError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.fake_adb_server import FakeAdbServer

# The four stops that need a person, each with words `needs_person` gives.
NEEDS_PERSON = [
    ("keyboard_stuck", "the keyboard did not go away"),
    ("relaunch_limit", "another app stayed in front"),
    ("relaunch_limit", "the app could not be brought back after 3 restarts"),
    ("dump_failed_repeatedly", "the screen could not be read"),
    ("not_sent", "a BACK was refused at the last check"),
    ("not_sent", "an app restart was refused at the last check"),
]
# The stops a run returns that need no person.
NO_PERSON = ["exhausted", "max_actions", "max_duration", "unreadable_restarted"]

PLAN_RING = "notify: ring the terminal when a person is needed"
PLAN_VIBRATE = (
    "notify: ring the terminal and vibrate the device once (500 ms) when a person"
    " is needed"
)
NO_VIBRATION = "note: the device could not be made to vibrate"


def person_line(words: str) -> str:
    return (
        f"uiprobe: the crawl stopped and needs a person: {words};"
        " fix the device, then start a new run"
    )


@pytest.fixture(autouse=True)
def _no_settle_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(crawl_press, "_press_settle", lambda _args: 0.0)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, vibrator=True
    )


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def press(
    capsys: pytest.CaptureFixture[str], fake_adb: FakeAdbServer, *argv: str
) -> tuple[int, str, str]:
    base = ["--adb-server", fake_adb.address, "crawl", SHOP, "--press", "--out"]
    code = cli.run([*base, "run", "--actions", "3", "--quiet", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


class Ending:
    """Replace how the real run ends: it runs on the fake device as usual,
    then `then` runs, and the result says `stop_reason` and `words`. `after`
    is where the device commands sent after the run begin."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fake_adb: FakeAdbServer,
        stop_reason: str,
        words: str | None,
        then: Callable[[], None] | None = None,
        *,
        after_reconnect: bool | None = None,
    ) -> None:
        self.fake_adb = fake_adb
        self.after: int | None = None
        real = crawl_press.crawl_run

        def ending(*args: object, **kwargs: object) -> object:
            result = real(*args, **kwargs)  # ty: ignore[invalid-argument-type]
            if then is not None:
                then()
            self.after = len(fake_adb.commands)
            return dataclasses.replace(
                result,
                stop_reason=stop_reason,
                needs_person=words,
                # as the library says it for the start words, unless given
                stop_after_reconnect=(
                    words == NOT_STARTED if after_reconnect is None else after_reconnect
                ),
            )

        monkeypatch.setattr(crawl_press, "crawl_run", ending)

    def sent_after(self) -> list[str]:
        """The shell commands sent after the run returned."""
        assert self.after is not None
        return [command for _, _, command in self.fake_adb.commands[self.after :]]


def vibrations(android: FakeAndroid) -> list[object]:
    return [i for i in android.inputs if i.kind == "vibrate"]


# -- the line on stderr ---------------------------------------------------------------


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize(("stop_reason", "words"), NEEDS_PERSON)
def test_the_line_says_why_and_the_summary_has_it(
    fake_adb, capsys, monkeypatch, stop_reason, words
):
    Ending(monkeypatch, fake_adb, stop_reason, words)
    code, text, err = press(capsys, fake_adb)
    assert code == 0
    assert err == person_line(words) + "\n"  # --quiet keeps it; no BEL: no tty
    assert f"stopped: {stop_reason}" in text
    assert PLAN_RING in text.splitlines()


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize("stop_reason", NO_PERSON)
def test_no_line_for_the_other_stops(fake_adb, capsys, monkeypatch, stop_reason):
    Ending(monkeypatch, fake_adb, stop_reason, None)
    code, _text, err = press(capsys, fake_adb, "--notify-device")
    assert (code, err) == (0, "")


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.usefixtures("here", "android")
def test_a_bel_comes_first_only_on_a_terminal(fake_adb, capsys, monkeypatch):
    Ending(monkeypatch, fake_adb, "keyboard_stuck", "the keyboard did not go away")
    terminal = _Terminal()
    monkeypatch.setattr(sys, "stderr", terminal)
    code, _text, _err = press(capsys, fake_adb)
    assert code == 0
    assert (
        terminal.getvalue() == "\a" + person_line("the keyboard did not go away") + "\n"
    )


@pytest.mark.usefixtures("here")
def test_a_real_stop_writes_the_line_and_the_summary_note(
    fake_adb, android, capsys, monkeypatch, tmp_path
):
    def failing_dump(_self: Device, **_kwargs: object) -> object:
        from uiprobe.errors import DumpError

        raise DumpError("uiautomator dump failed", details={"output": "x"})

    monkeypatch.setattr(Device, "dump", failing_dump)
    code, text, err = press(capsys, fake_adb)
    assert code == 0
    assert "stopped: dump_failed_repeatedly" in text
    line = person_line("the screen could not be read")
    assert err == line + "\n"
    summary = (tmp_path / "run" / "summary.txt").read_text(encoding="utf-8")
    assert f'Note: "{line}"' in summary.splitlines()
    assert vibrations(android) == []


# -- no vibration unless asked --------------------------------------------------------


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize(
    ("stop_reason", "words"), [*NEEDS_PERSON, ("not_sent", NOT_STARTED)]
)
@pytest.mark.parametrize(
    "switch", [(), ("--no-notify-device",)], ids=["default", "option_off"]
)
def test_without_notify_device_nothing_is_sent_after_the_run(
    fake_adb, capsys, monkeypatch, stop_reason, words, switch
):
    # Nothing goes to the device after crawl_run returns, as before the switch
    # existed: the commands of the run are the run's own.
    ending = Ending(monkeypatch, fake_adb, stop_reason, words)
    code, _text, err = press(capsys, fake_adb, *switch)
    assert (code, err) == (0, person_line(words) + "\n")
    assert ending.sent_after() == []
    assert fake_adb.unexpected == []


@pytest.mark.usefixtures("here")
def test_the_settings_file_turns_it_on_and_the_option_off(
    fake_adb, android, capsys, monkeypatch, here
):
    text = render_default_settings() + "[notify]\ndevice = true\n"
    (here / SETTINGS_FILE).write_text(text, encoding="utf-8")
    Ending(monkeypatch, fake_adb, "keyboard_stuck", "the keyboard did not go away")
    code, out, _err = press(capsys, fake_adb, "--json")
    assert code == 0
    result = json.loads(out)
    assert (result["notify_device"], result["notify_device_source"]) == (True, "file")
    assert len(vibrations(android)) == 1
    Ending(monkeypatch, fake_adb, "keyboard_stuck", "the keyboard did not go away")
    code, out, _err = press(capsys, fake_adb, "--no-notify-device", "--out", "run2")
    assert code == 0
    assert PLAN_RING in out.splitlines()
    assert len(vibrations(android)) == 1  # none more


# -- one vibration when asked ---------------------------------------------------------


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(("stop_reason", "words"), NEEDS_PERSON)
def test_notify_device_vibrates_once(
    fake_adb, android, capsys, monkeypatch, tmp_path, stop_reason, words
):
    ending = Ending(monkeypatch, fake_adb, stop_reason, words)
    code, text, err = press(capsys, fake_adb, "--notify-device")
    assert (code, err) == (0, person_line(words) + "\n")
    assert PLAN_VIBRATE in text.splitlines()
    # The proof of the device (as before a tap), then the one request.
    assert ending.sent_after() == [IDENTITY_COMMAND, FakeAndroid.vibrate_request(500)]
    assert len(vibrations(android)) == 1
    start = json.loads((tmp_path / "run" / "run-start.json").read_bytes())
    assert start["notify_device"] is True


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize("stop_reason", NO_PERSON)
def test_notify_device_sends_nothing_for_the_other_stops(
    fake_adb, android, capsys, monkeypatch, stop_reason
):
    ending = Ending(monkeypatch, fake_adb, stop_reason, None)
    code, _text, _err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert ending.sent_after() == []
    assert vibrations(android) == []


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(
    ("raised", "code"), [(KeyboardInterrupt(), 130), (AdbError("lost"), 10)]
)
def test_notify_device_sends_nothing_when_the_run_raises(
    fake_adb, android, capsys, monkeypatch, raised, code
):
    real = crawl_press.crawl_run
    after: list[int] = []

    def raising(*args: object, **kwargs: object) -> object:
        real(*args, **kwargs)  # ty: ignore[invalid-argument-type]
        after.append(len(fake_adb.commands))
        raise raised  # an interrupted run, or one that ended with error

    monkeypatch.setattr(crawl_press, "crawl_run", raising)
    got, _text, err = press(capsys, fake_adb, "--notify-device")
    assert got == code
    assert "needs a person" not in err
    assert fake_adb.commands[after[0] :] == []
    assert vibrations(android) == []


def test_the_run_start_record_has_no_key_when_off(
    fake_adb, android, capsys, here, monkeypatch
):
    Ending(monkeypatch, fake_adb, "exhausted", None)
    code, _text, _err = press(capsys, fake_adb)
    assert code == 0
    assert "notify_device" not in json.loads(
        (here / "run" / "run-start.json").read_bytes()
    )
    assert vibrations(android) == []


# -- the notes ------------------------------------------------------------------------


def _set_api(android: FakeAndroid, level: str) -> Callable[[], None]:
    def change() -> None:
        android.props["ro.build.version.sdk"] = level
        if level.isdigit():
            android.api = int(level)

    return change


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(
    ("level", "why"),
    [
        ("24", "no shell command on this Android version"),
        ("26", "this Android version allows at most 200 ms"),
        ("28", "this Android version allows at most 200 ms"),
        ("x", "the command failed"),  # the level cannot be read
    ],
)
def test_a_vibration_that_did_not_run_is_a_note(
    fake_adb, android, capsys, monkeypatch, level, why
):
    words = "the screen could not be read"
    ending = Ending(
        monkeypatch, fake_adb, "dump_failed_repeatedly", words, _set_api(android, level)
    )
    code, text, err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert err == f"{person_line(words)}\n{NO_VIBRATION} ({why})\n"
    assert "stopped: dump_failed_repeatedly" in text
    assert ending.sent_after() == [IDENTITY_COMMAND, FakeAndroid.vibrate_request(500)]
    assert vibrations(android) == []


@pytest.mark.usefixtures("here")
def test_a_failed_command_is_a_note(fake_adb, android, capsys, monkeypatch):
    # API 31 has no -B, which the script sends for API 33: the command fails.
    def mismatch() -> None:
        android.props["ro.build.version.sdk"] = "33"
        android.api = 31

    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words, mismatch)
    code, out, err = press(capsys, fake_adb, "--notify-device", "--json")
    assert code == 0
    assert err.splitlines()[-2:] == [
        person_line(words),
        f"{NO_VIBRATION} (the command failed)",
    ]
    result = json.loads(out)  # stdout is still one JSON document
    assert (result["stop_reason"], result["needs_person"]) == ("keyboard_stuck", words)
    assert result["notify_device"] is True
    assert vibrations(android) == []


PIN_NOTE = f"{NO_VIBRATION} (it could not be proven to be the device of this run)"


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(
    ("stop_reason", "words"),
    [
        ("not_sent", NOT_STARTED),
        # the restart for a screen that could not be read was taken back
        ("dump_failed_repeatedly", "the screen could not be read"),
    ],
)
def test_a_stop_that_followed_a_reconnect_gets_nothing(
    fake_adb, android, capsys, monkeypatch, stop_reason, words
):
    ending = Ending(monkeypatch, fake_adb, stop_reason, words, after_reconnect=True)
    code, _text, err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert err == f"{person_line(words)}\n{PIN_NOTE}\n"
    assert ending.sent_after() == []
    assert vibrations(android) == []


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(
    "listed",
    [
        {"serial": SERIAL, "state": "offline", "transport_id": TRANSPORT},
        {"serial": "R58M1234", "state": "device", "transport_id": TRANSPORT},
    ],
    ids=["offline", "another_device"],
)
def test_a_transport_that_cannot_be_proven_gets_nothing(
    fake_adb, android, capsys, monkeypatch, listed
):
    monkeypatch.setattr("adbwire.pin.REPIN_WAIT", 0.0)  # no real wait

    def swap() -> None:
        fake_adb.devices[:] = [listed]

    words = "another app stayed in front"
    ending = Ending(monkeypatch, fake_adb, "relaunch_limit", words, swap)
    code, text, err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert err == f"{person_line(words)}\n{PIN_NOTE}\n"
    assert "stopped: relaunch_limit" in text
    assert ending.sent_after() == []
    assert vibrations(android) == []


@pytest.mark.usefixtures("here")
def test_a_replacement_device_on_the_same_transport_gets_nothing(
    fake_adb, android, capsys, monkeypatch
):
    # Same serial, same transport number, another boot: the proof before the
    # vibration reads the identity again and refuses it.
    def replace_device() -> None:
        android.boot_id = "another-boot"

    words = "the keyboard did not go away"
    ending = Ending(monkeypatch, fake_adb, "keyboard_stuck", words, replace_device)
    code, text, err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert err == f"{person_line(words)}\n{PIN_NOTE}\n"
    assert "stopped: keyboard_stuck" in text
    assert ending.sent_after() == [IDENTITY_COMMAND]  # the read, no vibration
    assert vibrations(android) == []


@pytest.mark.usefixtures("here")
def test_ctrl_c_during_the_proof_sends_nothing(fake_adb, android, capsys, monkeypatch):
    def interrupted(_self: Device, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    def after_the_run() -> None:  # the command proves the device before it too
        monkeypatch.setattr(Device, "check_pin", interrupted)

    words = "the keyboard did not go away"
    ending = Ending(monkeypatch, fake_adb, "keyboard_stuck", words, after_the_run)
    code, text, err = press(capsys, fake_adb, "--notify-device")
    assert code == 0
    assert err == f"{person_line(words)}\n{PIN_NOTE}\n"
    assert "stopped: keyboard_stuck" in text
    assert ending.sent_after() == []
    assert vibrations(android) == []


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize("as_json", [False, True])
def test_ctrl_c_during_the_vibration_keeps_the_result(
    fake_adb, capsys, monkeypatch, as_json
):
    def interrupted(_self: Device, _ms: int = 500) -> object:
        raise KeyboardInterrupt

    monkeypatch.setattr(Device, "vibrate", interrupted)
    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, out, err = press(
        capsys, fake_adb, "--notify-device", *(["--json"] if as_json else [])
    )
    assert code == 0
    assert err.splitlines()[-2:] == [
        person_line(words),
        "note: the vibration request was stopped by Ctrl+C;"
        " the device may have vibrated",
    ]
    if as_json:
        assert json.loads(out)["stop_reason"] == "keyboard_stuck"
    else:
        assert "stopped: keyboard_stuck" in out


# -- options and settings -------------------------------------------------------------


@pytest.mark.usefixtures("here", "android")
def test_json_without_a_person_says_null(fake_adb, capsys, monkeypatch):
    Ending(monkeypatch, fake_adb, "exhausted", None)
    code, out, err = press(capsys, fake_adb, "--json")
    assert code == 0
    result = json.loads(out)
    assert result["needs_person"] is None
    assert (result["notify_device"], result["notify_device_source"]) == (
        False,
        "default",
    )
    assert PLAN_RING in err.splitlines()


@pytest.mark.usefixtures("here", "android")
def test_both_options_together_are_a_usage_error(fake_adb, capsys):
    code, _out, err = press(capsys, fake_adb, "--notify-device", "--no-notify-device")
    assert code == 2
    assert "--notify-device and --no-notify-device cannot be combined" in err


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize("option", ["--notify-device", "--no-notify-device"])
def test_the_options_are_used_only_when_pressing(fake_adb, capsys, option):
    code = cli.run(["--adb-server", fake_adb.address, "crawl", SHOP, option])
    err = capsys.readouterr().err
    assert code == 2
    assert f"{option} is used only when the crawl presses" in err


def _settings(here: Path, table: str) -> Path:
    path = here / SETTINGS_FILE
    path.write_text(render_default_settings() + table, encoding="utf-8")
    return path


def test_the_table_is_optional_and_written_as_a_comment(here):
    text = render_default_settings()
    assert "# [notify]\n# device = false\n" in text
    assert load_settings(here / SETTINGS_FILE).notify_device is False


@pytest.mark.parametrize(
    ("table", "value"),
    [("[notify]\ndevice = true\n", True), ("[notify]\ndevice = false\n", False)],
)
def test_the_device_key_is_read(here, table, value):
    assert load_settings(_settings(here, table)).notify_device is value
    assert load_settings(_settings(here, "[notify]\n")).notify_device is False


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('[notify]\ndevice = "yes"\n', "[notify] device: must be true or false"),
        ("[notify]\ndevice = 1\n", "[notify] device: must be true or false"),
        ('[notify]\ndesktop = "yes"\n', "[notify] desktop: must be true or false"),
        ("[notify]\nsound = true\n", "[notify] sound: unknown key"),
        ("notify = true\n", "[notify]: must be a table"),
    ],
)
def test_a_wrong_value_is_refused(here, table, message):
    path = here / SETTINGS_FILE
    text = render_default_settings()
    if table.startswith("notify"):  # a top-level key must come before the tables
        text = table + text
    else:
        text += table
    path.write_text(text, encoding="utf-8")
    with pytest.raises(SettingsError) as caught:
        load_settings(path)
    assert message in str(caught.value)


# -- the desktop notification ---------------------------------------------------------

PLAN_DESKTOP = (
    "notify: ring the terminal and show a desktop notification when a person is needed"
)
PLAN_BOTH = (
    "notify: ring the terminal, show a desktop notification and vibrate the device"
    " once (500 ms) when a person is needed"
)


class Desktop:
    """Stands in for `desktop.notify`: records the words and what had happened
    by then, and answers with `answer` (a note, or None: shown) or raises it."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        android: FakeAndroid | None = None,
        answer: str | BaseException | None = None,
    ) -> None:
        self.words: list[str] = []
        self.vibrations_before: list[int] = []
        self.out_before: list[str] = []

        def fake(words: str) -> str | None:
            self.words.append(words)
            if android is not None:
                self.vibrations_before.append(len(vibrations(android)))
            captured = capsys.readouterr()
            self.out_before.append(captured.out)
            # what was on stderr so far goes back, for the test's own read
            sys.stderr.write(captured.err)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        monkeypatch.setattr(desktop, "notify", fake)


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize(
    ("stop_reason", "words"), [*NEEDS_PERSON, ("not_sent", NOT_STARTED)]
)
@pytest.mark.parametrize(
    "switch",
    [(), ("--no-notify-desktop",), ("--notify-device",)],
    ids=["default", "option_off", "device_only"],
)
def test_without_notify_desktop_no_process_is_started(
    fake_adb, capsys, monkeypatch, processes, stop_reason, words, switch
):
    # Off unless asked: the one module that may start a process besides adb.py
    # is never called, and no process launch was even attempted.
    shown = Desktop(monkeypatch, capsys)
    Ending(monkeypatch, fake_adb, stop_reason, words)
    code, text, err = press(capsys, fake_adb, *switch)
    assert code == 0
    assert shown.words == []
    assert processes == []
    assert "desktop" not in err
    assert PLAN_BOTH not in text.splitlines()
    assert PLAN_DESKTOP not in text.splitlines()


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize(("stop_reason", "words"), NEEDS_PERSON)
def test_notify_desktop_shows_once_after_the_line(
    fake_adb, android, capsys, monkeypatch, tmp_path, stop_reason, words
):
    shown = Desktop(monkeypatch, capsys, android)
    ending = Ending(monkeypatch, fake_adb, stop_reason, words)
    code, text, err = press(capsys, fake_adb, "--notify-desktop")
    assert (code, err) == (0, person_line(words) + "\n")
    assert shown.words == [words]
    assert PLAN_DESKTOP in shown.out_before[0].splitlines()
    assert "stopped:" not in shown.out_before[0]  # the result comes after
    assert f"stopped: {stop_reason}" in text
    assert ending.sent_after() == []  # nothing goes to the device for it
    assert vibrations(android) == []
    start = json.loads((tmp_path / "run" / "run-start.json").read_bytes())
    assert start["notify_desktop"] is True
    assert "notify_device" not in start


@pytest.mark.usefixtures("here")
def test_with_both_the_vibration_comes_first(fake_adb, android, capsys, monkeypatch):
    shown = Desktop(monkeypatch, capsys, android, answer="note: x")
    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, _text, err = press(capsys, fake_adb, "--notify-desktop", "--notify-device")
    assert code == 0
    assert PLAN_BOTH in shown.out_before[0].splitlines()
    assert shown.vibrations_before == [1]
    assert err == f"{person_line(words)}\nnote: x\n"


@pytest.mark.usefixtures("here")
@pytest.mark.parametrize("stop_reason", NO_PERSON)
def test_notify_desktop_shows_nothing_for_the_other_stops(
    fake_adb, android, capsys, monkeypatch, stop_reason
):
    shown = Desktop(monkeypatch, capsys, android)
    Ending(monkeypatch, fake_adb, stop_reason, None)
    code, _text, err = press(capsys, fake_adb, "--notify-desktop")
    assert (code, err) == (0, "")
    assert shown.words == []


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize(
    "note",
    [
        "note: no desktop notification was shown (notify-send was not found)",
        "note: the desktop notification may not have been shown (osascript failed)",
        "note: the desktop notification may not have been shown"
        " (powershell.exe did not finish within 10 seconds)",
        "note: no desktop notification was shown"
        " (no desktop notification tool on this system)",
    ],
)
def test_a_note_goes_to_stderr_and_the_exit_code_stays(
    fake_adb, capsys, monkeypatch, note
):
    Desktop(monkeypatch, capsys, answer=note)
    words = "the screen could not be read"
    Ending(monkeypatch, fake_adb, "dump_failed_repeatedly", words)
    code, out, err = press(capsys, fake_adb, "--notify-desktop", "--json")
    assert code == 0
    assert err.splitlines()[-2:] == [person_line(words), note]
    result = json.loads(out)  # one document
    assert result["stop_reason"] == "dump_failed_repeatedly"


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize("as_json", [False, True])
def test_ctrl_c_during_the_desktop_notification_keeps_the_result(
    fake_adb, capsys, monkeypatch, as_json
):
    Desktop(monkeypatch, capsys, answer=KeyboardInterrupt())
    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, out, err = press(
        capsys, fake_adb, "--notify-desktop", *(["--json"] if as_json else [])
    )
    assert code == 0
    assert err.splitlines()[-2:] == [
        person_line(words),
        "note: the desktop notification was stopped by Ctrl+C",
    ]
    if as_json:
        assert json.loads(out)["stop_reason"] == "keyboard_stuck"
    else:
        assert "stopped: keyboard_stuck" in out


@pytest.mark.usefixtures("here", "android")
def test_the_settings_file_turns_the_desktop_on_and_the_option_off(
    fake_adb, capsys, monkeypatch, here
):
    shown = Desktop(monkeypatch, capsys)
    text = render_default_settings() + "[notify]\ndesktop = true\n"
    (here / SETTINGS_FILE).write_text(text, encoding="utf-8")
    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, out, _err = press(capsys, fake_adb, "--json")
    assert code == 0
    result = json.loads(out)
    assert (result["notify_desktop"], result["notify_desktop_source"]) == (
        True,
        "file",
    )
    assert shown.words == [words]
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, out, _err = press(capsys, fake_adb, "--no-notify-desktop", "--out", "run2")
    assert code == 0
    assert PLAN_RING in out.splitlines()
    assert shown.words == [words]  # none more
    start = json.loads((here / "run2" / "run-start.json").read_bytes())
    assert "notify_desktop" not in start


@pytest.mark.usefixtures("here", "android")
def test_json_says_the_desktop_is_off_by_default(fake_adb, capsys, monkeypatch):
    Ending(monkeypatch, fake_adb, "exhausted", None)
    code, out, _err = press(capsys, fake_adb, "--json")
    assert code == 0
    result = json.loads(out)
    assert (result["notify_desktop"], result["notify_desktop_source"]) == (
        False,
        "default",
    )


@pytest.mark.usefixtures("here", "android")
def test_both_desktop_options_together_are_a_usage_error(fake_adb, capsys):
    code, _out, err = press(capsys, fake_adb, "--notify-desktop", "--no-notify-desktop")
    assert code == 2
    assert "--notify-desktop and --no-notify-desktop cannot be combined" in err


@pytest.mark.usefixtures("here", "android")
@pytest.mark.parametrize("option", ["--notify-desktop", "--no-notify-desktop"])
def test_the_desktop_options_are_used_only_when_pressing(fake_adb, capsys, option):
    code = cli.run(["--adb-server", fake_adb.address, "crawl", SHOP, option])
    err = capsys.readouterr().err
    assert code == 2
    assert f"{option} is used only when the crawl presses" in err


def test_the_desktop_key_is_written_as_a_comment_and_read(here):
    assert "# [notify]\n# device = false\n# desktop = false\n" in (
        render_default_settings()
    )
    assert load_settings(here / SETTINGS_FILE).notify_desktop is False
    path = _settings(here, "[notify]\ndesktop = true\n")
    loaded = load_settings(path)
    assert (loaded.notify_desktop, loaded.notify_device) == (True, False)


@pytest.mark.usefixtures("here", "android")
def test_a_probe_error_keeps_the_result(fake_adb, capsys, monkeypatch):
    # The real `desktop.notify`, on Linux, with a PATH folder that cannot be
    # searched: the folder is skipped, the note says so, the result stays.
    started: list[list[str]] = []

    def is_program(path: str) -> bool:
        raise PermissionError(13, "Permission denied", path)

    def run(argv: list[str], **_kwargs: object) -> NoReturn:
        started.append(argv)
        raise AssertionError

    monkeypatch.setattr(
        desktop,
        "notify",
        functools.partial(
            desktop.notify,
            platform="linux",
            environ={"PATH": "/locked"},
            is_program=is_program,
            run=run,
        ),
    )
    words = "the keyboard did not go away"
    Ending(monkeypatch, fake_adb, "keyboard_stuck", words)
    code, out, err = press(capsys, fake_adb, "--notify-desktop", "--json")
    assert code == 0
    assert json.loads(out)["schema"] == "uiprobe.crawl_run/1"
    assert err.splitlines()[-2:] == [
        person_line(words),
        "note: no desktop notification was shown (notify-send was not found)",
    ]
    assert started == []
