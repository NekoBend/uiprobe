"""``ANDROID_ADB_SERVER_ADDRESS`` and the port rules end to end, for stateset.

The variable is read as the host of the adb server, as adb reads it: a command
that changes the device connects there and never starts adb for it, and a value
that is not an accepted host is a usage error before anything is contacted.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import pytest

import stateset.cli
from adbwire import adb

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

COMMANDS = (
    ["launch", "com.example.shop"],
    ["launch", "--restart", "com.example.shop"],
    ["vibrate"],
)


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
@pytest.mark.parametrize("argv", COMMANDS, ids=" ".join)
def test_every_command_connects_where_the_variable_says(
    argv: list[str],
    fake_adb: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
) -> None:
    # The fake adb server listens on 127.0.0.1 only, so on another loopback
    # address its port refuses: what counts is where the command tried.
    port = fake_adb.port
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.2")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(port))
    assert stateset.cli.run([*argv, "--json"]) == 3
    captured = capsys.readouterr()
    assert captured.err == ""
    details = json.loads(captured.out)["error"]["details"]
    assert details["address"] == f"tcp:127.0.0.2:{port}"
    assert details["start_skipped"] == "address_not_default"
    assert {target[:2] for target in connections} == {("127.0.0.2", port)}
    assert processes == []


@pytest.mark.usefixtures("no_default_server")
@pytest.mark.parametrize("argv", COMMANDS, ids=" ".join)
def test_a_value_that_is_not_a_host_is_a_usage_error(
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
) -> None:
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "adb.example")
    assert stateset.cli.run([*argv, "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["error"]["code"] == "usage_error"
    assert connections == []
    assert processes == []


def test_the_tests_clear_every_variable_that_names_adb() -> None:
    # An inherited ADBWIRE_ADB would change what the tests above see.
    from tests.adbwire.conftest import ENVIRONMENT_VARIABLES

    assert {"UIPROBE_ADB", "ADBWIRE_ADB"} <= set(ENVIRONMENT_VARIABLES)
    assert "ADBWIRE_ADB" not in os.environ
