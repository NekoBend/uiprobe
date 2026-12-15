"""The conditions of ``adb start-server``, end to end through adbwire alone.

A tool lists devices with `adbwire.select.devices` and `device_details`, and
builds its device on `_PinMixin`, naming its own variable for adb (here
``UIPROBE_ADB``, as uiprobe does). The default server address is replaced by
an unused loopback port that keeps ``is_default=True``, so nothing here
touches port 5037, and the adb executable is a script that records its
arguments.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from adbwire import adb
from adbwire.adb import ServerAddress
from adbwire.errors import AdbServerUnavailableError
from adbwire.pin import _PinMixin
from adbwire.select import device_details, devices

from .helpers import recording_adb, unused_address, unused_port

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the fake adb is a shell script"
)

# The tool's own variable that names adb, read before ADBWIRE_ADB.
TOOL = "UIPROBE_ADB"


class _ToolDevice(_PinMixin):
    """A tool's device: `_PinMixin` with the tool's variable for adb."""

    _TOOL_ADB_VARIABLE = TOOL


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adb, "START_RETRY_SECONDS", 0.1)
    monkeypatch.setattr(adb, "START_RETRY_INTERVAL", 0.02)


@pytest.fixture
def recorder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, ServerAddress]:
    """A recording adb found through the tool's variable, and a default server
    that is down."""
    script, log = recording_adb(tmp_path)
    monkeypatch.setenv(TOOL, str(script))
    down = ServerAddress("127.0.0.1", unused_port(), is_default=True)
    monkeypatch.setattr(adb, "DEFAULT_SERVER", down)
    return script, log, down


def unavailable(
    *, adb_server: str | None = None, start_server: bool = True
) -> AdbServerUnavailableError:
    """The error of `devices` called as a tool calls it."""
    with pytest.raises(AdbServerUnavailableError) as info:
        devices(adb_server=adb_server, start_server=start_server, tool_variable=TOOL)
    return info.value


def test_without_an_address_the_default_server_is_started_once(recorder):
    _, log, _ = recorder
    error = unavailable()
    assert error.details["start_attempted"] is True
    assert log.read_text().splitlines() == ["start-server"]
    assert (log.parent / "env.log").read_text().splitlines() == [
        "ADB_MDNS=0",
        "ADDRESS=||",
    ]


def test_start_server_false_never_runs_adb(recorder, processes):
    _, log, _ = recorder
    details = unavailable(start_server=False).details
    assert details["start_attempted"] is False
    assert details["start_skipped"] == "disabled"
    with pytest.raises(AdbServerUnavailableError) as info:
        device_details(start_server=False, tool_variable=TOOL)
    assert info.value.details["start_attempted"] is False
    with pytest.raises(AdbServerUnavailableError) as info:
        _ToolDevice(start_server=False)
    assert info.value.details["start_attempted"] is False
    assert not log.exists()
    assert processes == []


def test_a_device_starts_the_server_once_per_construction(recorder):
    _, log, _ = recorder
    with pytest.raises(AdbServerUnavailableError) as info:
        _ToolDevice()
    assert info.value.details["start_attempted"] is True
    assert log.read_text().splitlines() == ["start-server"]


@pytest.mark.parametrize("variable", ["ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_PORT"])
def test_an_address_from_the_environment_never_runs_adb(
    recorder, monkeypatch, variable
):
    _, log, _ = recorder
    unused = unused_address()
    value = unused if variable == "ADB_SERVER_SOCKET" else unused.rsplit(":", 1)[1]
    monkeypatch.setenv(variable, value)
    assert unavailable().details["start_skipped"] == "address_not_default"
    assert not log.exists()


def test_an_explicit_address_never_runs_adb(recorder):
    _, log, _ = recorder
    error = unavailable(adb_server=unused_address())
    assert error.details["start_skipped"] == "address_not_default"
    assert not log.exists()


def test_the_error_names_the_variables_that_name_adb(monkeypatch):
    monkeypatch.setattr(
        adb,
        "DEFAULT_SERVER",
        ServerAddress("127.0.0.1", unused_port(), is_default=True),
    )
    error = unavailable()
    assert error.details["start_skipped"] == "adb_not_found"
    assert "adb was not found" in error.message
    # Both variables that name adb, the tool's own first.
    assert "install platform-tools or set UIPROBE_ADB or ADBWIRE_ADB" in error.message
    with pytest.raises(AdbServerUnavailableError) as info:
        devices()
    assert "install platform-tools or set ADBWIRE_ADB" in info.value.message
    assert TOOL not in info.value.message


def test_adbwire_adb_is_read_after_the_tool_variable(recorder, monkeypatch):
    script, log, _ = recorder
    monkeypatch.delenv(TOOL)
    monkeypatch.setenv("ADBWIRE_ADB", str(script))
    assert unavailable().details["start_attempted"] is True
    assert log.read_text().splitlines() == ["start-server"]


def test_a_wrong_tool_variable_is_an_error_even_with_adbwire_adb(
    recorder, monkeypatch, tmp_path
):
    script, log, _ = recorder
    monkeypatch.setenv(TOOL, str(tmp_path / "missing"))
    monkeypatch.setenv("ADBWIRE_ADB", str(script))
    with pytest.raises(ValueError, match=r"^UIPROBE_ADB: not an existing file"):
        devices(tool_variable=TOOL)
    assert not log.exists()


def test_a_set_android_adb_server_address_never_runs_adb(
    recorder, monkeypatch, processes
):
    # The variable is read as the host of the server: a chosen address, for
    # which adb is never started.
    _, log, _ = recorder
    port = str(unused_port())
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.1")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", port)
    error = unavailable()
    assert error.details["start_skipped"] == "address_not_default"
    assert error.details["start_attempted"] is False
    assert error.details["address"] == f"tcp:127.0.0.1:{port}"
    assert "ANDROID_ADB_SERVER_ADDRESS is set" not in error.message
    assert not log.exists()
    assert processes == []


def test_an_empty_android_adb_server_address_counts_as_unset(recorder, monkeypatch):
    _, log, _ = recorder
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "")
    details = unavailable().details
    assert details["start_attempted"] is True
    assert "start_skipped" not in details
    assert log.read_text().splitlines() == ["start-server"]
    assert (log.parent / "env.log").read_text().splitlines() == [
        "ADB_MDNS=0",
        "ADDRESS=||",
    ]


def test_android_adb_server_address_with_a_port_is_refused(recorder, monkeypatch):
    # The variable holds a host only; a value with a port was ignored as an
    # address before, and is refused now, before anything is contacted.
    _, log, _ = recorder
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "192.0.2.1:1")
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_ADDRESS must be"):
        adb.resolve_server_address(None)
    assert not log.exists()
