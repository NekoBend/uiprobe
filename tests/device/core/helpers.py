"""Shared helpers of the device core tests: constants and the dump scripts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer, Response

DATA = Path(__file__).parents[2] / "data"


SERIAL = "emulator-5554"


# --- dump ---

# The folder of one dump, and the file in it.
FOLDER = r"/data/local/tmp/uiprobe-[0-9a-f]{16}"

LOGIN_XML = (DATA / "dump_login.xml").read_bytes()


DUMPSYS = b"""\
  mCurrentFocus=Window{4f2a1c u0 com.example.shop/com.example.shop.LoginActivity}
  mFocusedApp=ActivityRecord{1 u0 com.example.shop/.LoginActivity t12}
"""


def dumped(command: str) -> bytes:
    """What the device prints when it has dumped: the path that `command` names."""
    path = command.rsplit(" ", 1)[1]
    return f"UI hierchary dumped to: {path}\n".encode()


def script_dump(
    server: FakeAdbServer,
    *,
    dumpsys: bytes = DUMPSYS,
    xml: bytes = LOGIN_XML,
    wm_size: Response = b"",
) -> None:
    server.on_shell(SERIAL, "wm size", wm_size)
    server.on_shell(SERIAL, "getprop ro.build.version.sdk", b"36\n")
    server.on_shell(SERIAL, "dumpsys window", dumpsys)
    server.on_shell(
        SERIAL,
        re.compile(rf"^mkdir -m 700 ({FOLDER}) && uiautomator dump \1/screen\.xml\Z"),
        dumped,
    )
    server.on_exec(
        SERIAL,
        re.compile(rf"^cat {FOLDER}/screen\.xml\Z"),
        xml,
    )


def requests_of(server: FakeAdbServer, prefix: str) -> list[str]:
    return [r for r in server.requests if r.startswith(prefix)]
