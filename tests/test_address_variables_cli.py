"""``ANDROID_ADB_SERVER_ADDRESS`` and the port rules end to end, for each program.

The variable is read as the host of the adb server, as adb reads it: a
command connects there and never starts adb for it, and a value that is not
an accepted host is a usage error before anything is contacted. The device
choice is shared by the four programs, so each program is run once on the
same rule.
"""

from __future__ import annotations

import importlib
import json
import os
import socket
from typing import TYPE_CHECKING

import pytest

from adbwire import adb
from tests.adbwire.helpers import unused_port
from uiprobe import cli

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"


def run_json(
    run: Callable[[Sequence[str]], int],
    capsys: pytest.CaptureFixture[str],
    *argv: str,
) -> tuple[int, dict]:
    code = run([*argv, "--json"])
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, json.loads(captured.out)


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
def test_devices_connects_to_the_address_of_the_variable(
    fake_adb: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    processes: list[list[str]],
) -> None:
    fake_adb.add_device(SERIAL)
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.1")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(fake_adb.port))
    code, payload = run_json(cli.run, capsys, "devices")
    assert code == 0
    assert [d["serial"] for d in payload["devices"]] == [SERIAL]
    assert fake_adb.requests
    assert processes == []


@pytest.mark.usefixtures("no_default_server")
@pytest.mark.parametrize("value", ["adb.example", "::1", "[192.0.2.1]", "[::1]:5037"])
def test_a_value_that_is_not_a_host_is_a_usage_error(
    value: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
) -> None:
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", value)
    code, payload = run_json(cli.run, capsys, "devices")
    assert code == 2
    assert payload["error"]["code"] == "usage_error"
    message = payload["error"]["message"]
    assert message.startswith("ANDROID_ADB_SERVER_ADDRESS must be an IP address")
    assert message.endswith(f"got {value!r}")
    assert connections == []
    assert processes == []


@pytest.mark.usefixtures("no_default_server")
def test_a_bracketed_ipv6_value_is_where_the_command_connects(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
) -> None:
    # The fake adb server listens on IPv4 only, so the command fails to
    # connect; what counts is where it tried, and that adb was not started.
    port = unused_port()
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "[::1]")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(port))
    code, payload = run_json(cli.run, capsys, "devices")
    assert code == 3
    details = payload["error"]["details"]
    assert details["address"] == f"tcp:[::1]:{port}"
    assert details["start_skipped"] == "address_not_default"
    assert details["start_attempted"] is False
    assert {target[:2] for target in connections} == {("::1", port)}
    assert processes == []


@pytest.mark.usefixtures("no_default_server")
def test_a_zone_without_its_interface_is_an_unreachable_server(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
) -> None:
    # Well formed, but the interface is not there: exit 3, not a usage error.
    def no_interface(_name: str) -> int:
        raise OSError("no such device")

    monkeypatch.setattr(socket, "if_nametoindex", no_interface)
    server = "tcp:[fe80::1%vpn0]:5037"
    code, payload = run_json(cli.run, capsys, "devices", "--adb-server", server)
    assert code == 3
    assert payload["error"]["code"] == "adb_server_unavailable"
    assert payload["error"]["details"]["address"] == server
    assert "'vpn0'" in payload["error"]["details"]["reason"]
    # A zone that cannot name an interface is still a usage error.
    bad = "tcp:[fe80::1%a!b]:5037"
    code, payload = run_json(cli.run, capsys, "devices", "--adb-server", bad)
    assert (code, payload["error"]["code"]) == (2, "usage_error")
    assert connections == []
    assert processes == []


@pytest.mark.usefixtures("no_default_server")
def test_a_six_digit_port_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
) -> None:
    for argv, variable in (
        (["devices", "--adb-server", "tcp:127.0.0.1:005037"], None),
        (["devices"], "ADB_SERVER_SOCKET"),
        (["devices"], "ANDROID_ADB_SERVER_PORT"),
    ):
        if variable == "ADB_SERVER_SOCKET":
            monkeypatch.setenv(variable, "tcp:127.0.0.1:0005037")
        elif variable is not None:
            monkeypatch.delenv("ADB_SERVER_SOCKET")
            monkeypatch.setenv(variable, "0005037")
        code, payload = run_json(cli.run, capsys, *argv)
        assert code == 2, argv
        assert payload["error"]["code"] == "usage_error"
        assert "invalid port" in payload["error"]["message"]
    assert connections == []


@pytest.mark.usefixtures("no_default_server")
@pytest.mark.parametrize(
    ("program", "argv"),
    [
        ("uiprobe", ["dump"]),
        ("uidrive", ["key", "back"]),
        ("stateset", ["vibrate"]),
        ("uicrawl", ["crawl", "com.example.shop"]),
    ],
)
def test_every_program_connects_where_the_variable_says(
    program: str,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
    tmp_path: Path,
) -> None:
    # The device choice is shared, so each program goes to the same address
    # and starts no adb for it.
    from uicrawl.settings import SETTINGS_FILE, render_default_settings

    monkeypatch.chdir(tmp_path)
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    port = unused_port()
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.1")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(port))
    run = importlib.import_module(f"{program}.cli").run
    code, payload = run_json(run, capsys, *argv)
    assert code == 3
    details = payload["error"]["details"]
    assert details["address"] == f"tcp:127.0.0.1:{port}"
    assert details["start_skipped"] == "address_not_default"
    assert {target[:2] for target in connections} == {("127.0.0.1", port)}
    assert processes == []


def test_the_tests_clear_every_variable_that_names_adb() -> None:
    # An inherited ADBWIRE_ADB would change what the tests above see.
    from tests.adbwire.conftest import ENVIRONMENT_VARIABLES

    assert {"UIPROBE_ADB", "ADBWIRE_ADB"} <= set(ENVIRONMENT_VARIABLES)
    assert "ADBWIRE_ADB" not in os.environ
