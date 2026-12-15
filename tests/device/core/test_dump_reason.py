"""What a failed ``uiautomator dump`` printed is shown, cleaned, in the error."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests import family
from tests.device.core.helpers import SERIAL, requests_of, script_dump
from tests.fake_device import FakeAndroid
from tests.uicrawl.crawl_driver.helpers import SCREENS, SHOP, TRANSPORT
from tests.uicrawl.crawl_driver.helpers import SERIAL as CRAWL_SERIAL
from uicrawl import Device
from uicrawl.cli import crawl_press
from uicrawl.settings import SETTINGS_FILE, render_default_settings
from uiprobe.device.reads import DUMP_REASON_LIMIT, dump_failure_reason
from uiprobe.errors import DumpError

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

IDLE = b"ERROR: could not get idle state.\n"
NULL_ROOT = b"null root node returned by UiTestAutomationBridge.\n"
DUMP_COMMAND = re.compile(r"^uiautomator dump ")


def failing(server: FakeAdbServer, output: bytes) -> None:
    script_dump(server)
    server.on_shell(SERIAL, DUMP_COMMAND, output, first=True)


def dump_error(server: FakeAdbServer) -> DumpError:
    with pytest.raises(DumpError) as caught:
        Device(adb_server=server.address).dump()
    return caught.value


def test_the_idle_state_failure_names_the_reason(phone):
    failing(phone, IDLE)
    error = dump_error(phone)
    assert error.message == (
        "uiautomator dump failed (the device said: could not get idle state.)"
    )
    assert error.details["device_reason"] == "could not get idle state."
    assert error.details["output"] == "ERROR: could not get idle state."


def test_the_null_root_failure_names_the_reason(phone):
    failing(phone, NULL_ROOT)
    error = dump_error(phone)
    assert error.details["device_reason"] == (
        "null root node returned by UiTestAutomationBridge."
    )
    assert error.message.endswith(
        "(the device said: null root node returned by UiTestAutomationBridge.)"
    )


def test_the_json_error_carries_the_reason(phone, capsys):
    failing(phone, IDLE)
    code = family.run(["--adb-server", phone.address, "dump", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 11
    assert payload["error"]["code"] == "dump_failed"
    assert payload["error"]["details"]["device_reason"] == "could not get idle state."
    assert payload["error"]["message"].endswith(
        "(the device said: could not get idle state.)"
    )


def test_the_text_error_shows_the_clause(phone, capsys):
    failing(phone, IDLE)
    code = family.run(["--adb-server", phone.address, "dump"])
    err = capsys.readouterr().err
    assert code == 11
    assert err == (
        "uiprobe: error: uiautomator dump failed"
        " (the device said: could not get idle state.)\n"
    )


def test_a_hostile_reason_reaches_neither_the_terminal_nor_json_raw(phone, capsys):
    hostile = (
        b"ERROR: \x1b[31mred\x1b[0m \x1b]0;title\x07bad\x00\x08 \xe2\x80\xaeevil\n"
    )
    failing(phone, hostile)
    code = family.run(["--adb-server", phone.address, "dump"])
    err = capsys.readouterr().err
    assert code == 11
    assert "\x1b" not in err
    assert err.count("\n") == 1
    assert "(the device said: red bad evil)" in err
    failing(phone, hostile)
    family.run(["--adb-server", phone.address, "dump", "--json"])
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert json.loads(out)["error"]["details"]["device_reason"] == "red bad evil"


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("ERROR: could not get idle state.\n", "could not get idle state."),
        ("a\x1b[1;31mb\x1b[0mc", "a b c"),
        ("a\x00b\x07c\x7fd", "abcd"),
        ("one\r\n\ttwo   three\u00a0four", "one two three four"),
        ("x\x1b]8;;http://e\x1b\\link\x1b]8;;\x1b\\", "x link"),
        ("\x9b31mhi", "hi"),
        ("a​b‮c\ud800d", "abcd"),
        ("error:   fine", "fine"),
        ("", ""),
        ("\x1b[0m\x00\x07  \n\t", ""),
    ],
)
def test_cleaning(raw, cleaned):
    assert dump_failure_reason(raw) == cleaned


def test_a_very_long_output_is_cut(phone):
    failing(phone, b"ERROR: " + b"word " * 500)
    error = dump_error(phone)
    reason = error.details["device_reason"]
    assert isinstance(reason, str)
    assert len(reason) <= DUMP_REASON_LIMIT == 200
    assert reason.startswith("word word")
    assert error.message == f"uiautomator dump failed (the device said: {reason})"


@pytest.mark.parametrize("output", [b"", b"\n", b"\x1b[0m\x07\n", b"ERROR:\n"])
def test_empty_or_noise_output_adds_nothing(phone, output):
    failing(phone, output)
    error = dump_error(phone)
    assert error.message == "uiautomator dump failed"
    assert "device_reason" not in error.details


def test_nothing_new_is_sent_to_the_device(phone):
    failing(phone, IDLE)
    dump_error(phone)
    shell = [r for r in phone.requests if r.startswith("shell:")]
    assert len(requests_of(phone, "shell:uiautomator dump ")) == 1
    assert [r for r in shell if "uiautomator" in r] == requests_of(
        phone, "shell:uiautomator dump "
    )
    # The same commands as a failing dump made before: the dump, then rm.
    assert len(requests_of(phone, "shell:rm -f ")) == 1
    assert not any("logcat" in r or "getevent" in r for r in shell)


def test_a_timeout_has_no_reason(phone, monkeypatch):
    from tests.adbwire.fake_adb_server import Stall

    monkeypatch.setattr("uiprobe.device.reads.DUMP_TIMEOUT", 0.2)
    script_dump(phone)
    phone.on_shell(SERIAL, DUMP_COMMAND, Stall(), first=True)
    error = dump_error(phone)
    assert "device_reason" not in error.details


def test_the_hidden_text_rule_covers_the_reason():
    error = DumpError(
        "uiautomator dump failed (the device said: secret words)",
        details={"output": "ERROR: secret words", "device_reason": "secret words"},
    )
    crawl_press._hide_device_text(error)
    assert "secret" not in error.message
    assert "secret" not in json.dumps(error.details)
    assert error.message.startswith("uiautomator dump failed (the device said: (")


@pytest.mark.parametrize("flag", [[], ["--no-record-text"]])
def test_the_run_folder_never_holds_the_reason(
    fake_adb, capsys, tmp_path, monkeypatch, flag
):
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crawl_press, "_press_settle", lambda _args: 0.0)
    android = FakeAndroid(
        fake_adb, CRAWL_SERIAL, SCREENS, start="home", transport_id=TRANSPORT
    )
    android.fail_dump(3, 4, 5, 6, 7, 8)
    out = tmp_path / "run"
    code = family.run(
        [
            "--adb-server",
            fake_adb.address,
            "crawl",
            SHOP,
            "--press",
            "--out",
            str(out),
            *flag,
        ]
    )
    shown = capsys.readouterr().out
    assert code == 0
    assert "stopped: dump_failed_repeatedly" in shown
    assert "idle state" not in shown
    files = [p for p in Path(out).rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert b"idle state" not in path.read_bytes(), path


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("outer ERROR: inner", "outer ERROR: inner"),
        ("  \n ERROR:  first", "first"),
        ("ERROR: \x1b(B", ""),
        ("ERROR: a\x1b(Bb\x1b)0c\x1b#8d", "a b c d"),
    ],
)
def test_the_prefix_is_anchored_and_escapes_with_intermediates_go(raw, cleaned):
    assert dump_failure_reason(raw) == cleaned


def test_a_huge_reply_costs_a_bounded_prefix(phone, monkeypatch):
    seen = []
    real = dump_failure_reason

    def spy(text):
        seen.append(len(text))
        return real(text)

    monkeypatch.setattr("uiprobe.device.reads.dump_failure_reason", spy)
    assert real("x" * 16_000_000) == "x" * 200
    assert real("\x1b]" + "y" * 16_000_000) == ""
    failing(phone, b"ERROR: " + b"z" * 3_000_000)
    error = dump_error(phone)
    assert error.code == "dump_failed"
    assert error.details["device_reason"] == "z" * 200


def test_a_failing_cleaner_keeps_the_plain_dump_error(phone, monkeypatch):
    def broken(_text):
        raise MemoryError

    monkeypatch.setattr("uiprobe.device.reads.dump_failure_reason", broken)
    failing(phone, IDLE)
    error = dump_error(phone)
    assert error.message == "uiautomator dump failed"
    assert "device_reason" not in error.details
    assert error.details["output"] == "ERROR: could not get idle state."
