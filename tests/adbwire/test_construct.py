"""Constructing a device and listing devices, with adbwire alone.

A tool's device is built on `_PinMixin` and names the tool's own variable for
adb (here ``UIPROBE_ADB``, as uiprobe does); `devices` takes the same
variable. These are the rules of building the client and choosing the device.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from adbwire import adb
from adbwire.adb import ServerAddress
from adbwire.errors import (
    AdbServerUnavailableError,
    DeviceNotFoundError,
    MultipleDevicesError,
)
from adbwire.pin import _PinMixin
from adbwire.select import devices

from .helpers import unused_address

if TYPE_CHECKING:
    from .fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"
# The tool's own variable that names adb, read before ADBWIRE_ADB.
TOOL = "UIPROBE_ADB"


class _ToolDevice(_PinMixin):
    """A tool's device: `_PinMixin` with the tool's variable for adb."""

    _TOOL_ADB_VARIABLE = TOOL


@pytest.fixture
def phone(fake_adb: FakeAdbServer) -> FakeAdbServer:
    fake_adb.add_device(SERIAL, model="Pixel_8")
    return fake_adb


def phone_server(phone: FakeAdbServer, *, default: bool) -> ServerAddress:
    """Point the default server at the fake (is_default keeps its meaning)."""
    return ServerAddress("127.0.0.1", phone.port, is_default=default)


def test_devices_lists_every_state(fake_adb):
    fake_adb.add_device("a", model="M")
    fake_adb.add_device("b", "unauthorized")
    found = devices(adb_server=fake_adb.address, tool_variable=TOOL)
    assert [(d.serial, d.state, d.model) for d in found] == [
        ("a", "device", "M"),
        ("b", "unauthorized", None),
    ]


def test_device_selects_at_construction(phone):
    device = _ToolDevice(adb_server=phone.address)
    assert device.serial == SERIAL
    assert device.info.model == "Pixel_8"


def test_device_fails_immediately_when_none_matches(phone):
    with pytest.raises(DeviceNotFoundError):
        _ToolDevice("other", adb_server=phone.address)


def test_device_multiple_devices(phone):
    phone.add_device("emulator-5556")
    with pytest.raises(MultipleDevicesError):
        _ToolDevice(adb_server=phone.address)
    device = _ToolDevice("emulator-5556", adb_server=phone.address)
    assert device.serial == "emulator-5556"


def test_device_reports_unreachable_server():
    with pytest.raises(AdbServerUnavailableError):
        _ToolDevice(adb_server=unused_address(), start_server=False)


def test_device_rejects_bad_server_address():
    with pytest.raises(ValueError, match="adb server argument"):
        _ToolDevice(adb_server="localhost:5037")


def test_device_rejects_missing_adb_file(tmp_path):
    with pytest.raises(ValueError, match="adb argument"):
        devices(adb=tmp_path / "nope", tool_variable=TOOL)


def test_device_rejects_non_string_arguments(phone):
    with pytest.raises(TypeError, match="adb_server must be a string"):
        _ToolDevice(adb_server=5037)  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError, match="serial must be a string"):
        _ToolDevice(5554, adb_server=phone.address)  # ty: ignore[invalid-argument-type]


def test_device_rejects_an_empty_server_address_and_serial(phone):
    with pytest.raises(ValueError, match="adb server argument"):
        _ToolDevice(adb_server="")
    with pytest.raises(DeviceNotFoundError):
        _ToolDevice("", adb_server=phone.address)


def test_a_stale_tool_variable_does_not_break_an_explicit_server(
    phone, monkeypatch, tmp_path
):
    # adb is only ever run to start a default server nobody chose.
    monkeypatch.setenv(TOOL, str(tmp_path / "removed-sdk" / "adb"))
    assert _ToolDevice(adb_server=phone.address).serial == SERIAL
    found = devices(adb_server=phone.address, tool_variable=TOOL)
    assert [d.serial for d in found] == [SERIAL]
    monkeypatch.setenv("ADB_SERVER_SOCKET", phone.address)
    assert _ToolDevice().serial == SERIAL


def test_a_stale_tool_variable_does_not_break_no_start_server(
    phone, monkeypatch, tmp_path
):
    monkeypatch.setenv(TOOL, str(tmp_path / "removed-sdk" / "adb"))
    monkeypatch.setattr(adb, "DEFAULT_SERVER", phone_server(phone, default=True))
    assert _ToolDevice(start_server=False).serial == SERIAL


def test_a_stale_tool_variable_does_not_break_a_blocked_start(
    phone, monkeypatch, tmp_path
):
    # A non-empty ANDROID_ADB_SERVER_ADDRESS chooses the address, so adb is
    # never started and never looked for.
    monkeypatch.setenv(TOOL, str(tmp_path / "removed-sdk" / "adb"))
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.1")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(phone.port))
    monkeypatch.setattr(
        adb, "DEFAULT_SERVER", ServerAddress("127.0.0.1", 1, is_default=True)
    )
    assert _ToolDevice().serial == SERIAL


def test_an_empty_android_adb_server_address_does_not_hide_a_stale_adb(
    phone, monkeypatch, tmp_path
):
    monkeypatch.setenv(TOOL, str(tmp_path / "removed-sdk" / "adb"))
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "")
    monkeypatch.setattr(adb, "DEFAULT_SERVER", phone_server(phone, default=True))
    with pytest.raises(ValueError, match=TOOL):
        _ToolDevice()


def test_a_stale_tool_variable_still_fails_when_it_could_be_used(
    phone, monkeypatch, tmp_path
):
    monkeypatch.setenv(TOOL, str(tmp_path / "removed-sdk" / "adb"))
    monkeypatch.setattr(adb, "DEFAULT_SERVER", phone_server(phone, default=True))
    with pytest.raises(ValueError, match=TOOL):
        _ToolDevice()


def test_an_explicit_adb_argument_is_checked_even_when_unused(phone, tmp_path):
    with pytest.raises(ValueError, match="adb argument"):
        _ToolDevice(adb_server=phone.address, adb=tmp_path / "nope")
    with pytest.raises(ValueError, match="adb argument"):
        devices(adb_server=phone.address, adb="", tool_variable=TOOL)


def test_shell_decodes_with_replacement(phone):
    phone.on_shell(SERIAL, "echo hi", b"caf\xc3\xa9 \xff")
    assert _ToolDevice(adb_server=phone.address)._shell("echo hi") == "café �"
