"""An error that the library raises itself, seen through the command line."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.device.core.helpers import dumped
from uiprobe import Device
from uiprobe.cli import run

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

DATA = Path(__file__).parent / "data"
SERIAL = "emulator-5554"


def invoke(capsys, *argv: str) -> tuple[int, str, str]:
    code = run(list(argv))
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
        re.compile(r"^mkdir -m 700 \S+ && uiautomator dump "),
        dumped,
    )
    fake_adb.on_exec(
        SERIAL, re.compile(r"^cat "), (DATA / "dump_login.xml").read_bytes()
    )
    return fake_adb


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
