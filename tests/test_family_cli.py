"""Command lines of the family run through `tests.family`: cases that reach
the programs built on uiprobe (stateset, uidrive, uicrawl).

They were in tests/test_cli.py, which tests uiprobe's own command line. The
help of a command of another program, and a library error raised by a
uicrawl Device, are cases of those programs too; here they count as their
tests (tests/test_clishared_names_used.py).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests import family
from uicrawl import Device

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

DATA = Path(__file__).parent / "data"
SERIAL = "emulator-5554"


def invoke(capsys, *argv: str) -> tuple[int, str, str]:
    code = family.run(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def error_code(out: str) -> str:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]["code"]


@pytest.fixture
def phone(fake_adb: FakeAdbServer) -> FakeAdbServer:
    fake_adb.add_device(SERIAL, model="Pixel_8")
    fake_adb.on_shell(SERIAL, "getprop ro.build.version.sdk", b"36\n")
    fake_adb.on_shell(SERIAL, "getprop ro.kernel.qemu", b"1\n")
    fake_adb.on_shell(
        SERIAL,
        "dumpsys window",
        b"  mFocusedApp=ActivityRecord{1 u0 com.example.shop/.Main t3}\n",
    )
    fake_adb.on_shell(
        SERIAL,
        re.compile(r"^uiautomator dump "),
        b"UI hierchary dumped to: /data/local/tmp/x.xml\n",
    )
    fake_adb.on_exec(
        SERIAL, re.compile(r"^cat "), (DATA / "dump_login.xml").read_bytes()
    )
    return fake_adb


@pytest.mark.parametrize(
    ("command", "quoted"),
    [
        ("launch", "am force-stop --user current"),
        ("launch", "am start -W --user current"),
        ("crawl", "am force-stop --user current"),
    ],
)
def test_help_quotes_the_commands_with_their_user(capsys, command, quoted):
    # The help names the app stop and start as they are sent.
    code, out, _ = invoke(capsys, command, "--help")
    assert code == 0
    assert quoted in " ".join(out.split())


def test_a_type_error_from_the_library_reaches_the_user_as_usage_error(
    phone, capsys, monkeypatch
):
    monkeypatch.setattr(
        "uiprobe.cli.commands.Device",
        lambda *_a, **_k: Device(5554, adb_server=phone.address),  # ty: ignore[invalid-argument-type]
    )
    code, out, _ = invoke(capsys, "dump", "--json")
    assert (code, error_code(out)) == (2, "usage_error")
    assert "serial must be a string" in json.loads(out)["error"]["message"]
