"""``ANDROID_ADB_SERVER_ADDRESS`` and the port rules end to end, for uidrive.

The variable is read as the host of the adb server, as adb reads it: an input
command connects there and never starts adb for it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

import uidrive.cli
from adbwire import adb

if TYPE_CHECKING:
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer


@pytest.fixture
def no_default_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default address is a port nothing listens on, and adb is not found."""
    monkeypatch.setattr(
        adb, "DEFAULT_SERVER", adb.ServerAddress("127.0.0.1", 1, is_default=True)
    )
    for variable in ("UIPROBE_ADB", "ADBWIRE_ADB", "ADB_SERVER_SOCKET"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("PATH", "")


@pytest.mark.usefixtures("no_default_server")
@pytest.mark.parametrize(
    "argv",
    [
        ["tap", "--xy", "1", "2"],
        ["swipe", "--from", "1", "2", "--to", "3", "4"],
        ["key", "back"],
        ["type", "a"],
    ],
    ids=lambda argv: argv[0],
)
def test_every_command_connects_where_the_variable_says(
    argv: list[str],
    fake_adb: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
    tmp_path: Path,
) -> None:
    # `key` reads ./uiprobe.toml: run where there is none.
    monkeypatch.chdir(tmp_path)
    # The fake adb server listens on 127.0.0.1 only, so on another loopback
    # address its port refuses: what counts is where the command tried.
    port = fake_adb.port
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.2")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(port))
    assert uidrive.cli.run([*argv, "--json"]) == 3
    captured = capsys.readouterr()
    assert captured.err == ""
    details = json.loads(captured.out)["error"]["details"]
    assert details["address"] == f"tcp:127.0.0.2:{port}"
    assert details["start_skipped"] == "address_not_default"
    assert {target[:2] for target in connections} == {("127.0.0.2", port)}
    assert processes == []
