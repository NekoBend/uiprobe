"""Tests of the adb socket client against the fake adb server."""

from __future__ import annotations

import _thread
import contextlib
import dataclasses
import errno
import importlib
import os
import re
import selectors
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from adbwire import adb
from adbwire.adb import (
    DEFAULT_SERVER,
    AdbClient,
    DeviceInfo,
    ServerAddress,
    find_adb,
    parse_devices_l,
    quote_args,
    resolve_server_address,
)
from adbwire.errors import (
    AdbError,
    AdbServerUnavailableError,
    AdbVariableError,
    AdbwireError,
    DeviceNotFoundError,
    DeviceOfflineError,
    DeviceUnauthorizedError,
)

from .fake_adb_server import Fail, FakeAdbServer, Stall, Trickle
from .helpers import allow_port, recording_adb, unused_port

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def client_for(server: FakeAdbServer) -> AdbClient:
    host, port = server.address.removeprefix("tcp:").rsplit(":", 1)
    return AdbClient(ServerAddress(host, int(port)), timeout=2)


# --- ServerAddress and resolve_server_address ---


def test_server_address_str() -> None:
    assert str(DEFAULT_SERVER) == "tcp:127.0.0.1:5037"
    assert str(ServerAddress("::1", 9)) == "tcp:[::1]:9"
    assert DEFAULT_SERVER.is_default


def test_resolve_default_and_empty_environment_values() -> None:
    assert resolve_server_address(None, {}) is DEFAULT_SERVER
    env = {"ADB_SERVER_SOCKET": "", "ANDROID_ADB_SERVER_PORT": ""}
    assert resolve_server_address(None, env) is DEFAULT_SERVER


def test_resolve_empty_argument_is_an_error_not_the_default() -> None:
    # `--adb-server "$UNSET"` must not fall back to (and start) the local server.
    with pytest.raises(ValueError, match="adb server argument"):
        resolve_server_address("", {})
    with pytest.raises(ValueError, match="adb server argument"):
        resolve_server_address("", {"ADB_SERVER_SOCKET": "tcp:10.0.0.1:1"})


@pytest.mark.parametrize("value", [5037, b"tcp:10.0.0.1:1", ["tcp:10.0.0.1:1"]])
def test_resolve_rejects_non_string_argument(value: object) -> None:
    with pytest.raises(TypeError, match="adb_server must be a string"):
        resolve_server_address(value, {})  # ty: ignore[invalid-argument-type]


def test_resolve_rejects_huge_port_numbers() -> None:
    with pytest.raises(ValueError, match="invalid port"):
        resolve_server_address("tcp:127.0.0.1:" + "1" * 5000, {})


def test_resolve_uses_process_environment_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADB_SERVER_SOCKET", "tcp:10.0.0.2:6000")
    assert resolve_server_address() == ServerAddress("10.0.0.2", 6000)


def test_resolve_order() -> None:
    env = {"ADB_SERVER_SOCKET": "tcp:10.0.0.3:1111", "ANDROID_ADB_SERVER_PORT": "2222"}
    assert resolve_server_address("tcp:10.0.0.4:1000", env) == ServerAddress(
        "10.0.0.4", 1000
    )
    assert resolve_server_address(None, env) == ServerAddress("10.0.0.3", 1111)
    port_only = {"ANDROID_ADB_SERVER_PORT": "2222"}
    address = resolve_server_address(None, port_only)
    assert address == ServerAddress("127.0.0.1", 2222)
    assert not address.is_default


def test_resolve_explicit_default_value_is_not_default() -> None:
    assert not resolve_server_address("tcp:127.0.0.1:5037", {}).is_default


def _no_lookup(*args: object, **_kwargs: object) -> None:
    msg = f"name resolution attempted: {args!r}"
    raise AssertionError(msg)


@pytest.mark.parametrize(
    "value",
    [
        "tcp:adb.example.invalid:5037",
        "tcp:example:5037",
        "tcp:127.0.0.1.example:5037",
        "tcp:[adb.example.invalid]:5037",
        "tcp:[127.0.0.1]:5037",
        "tcp:[localhost]:5037",
        "tcp:[LocalHost]:5037",
        "tcp:localhost.:5037",
        "tcp:1.2.3:5037",
    ],
)
def test_resolve_rejects_host_names_without_any_lookup(
    value: str, monkeypatch: pytest.MonkeyPatch, connections: list[tuple[object, ...]]
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "gethostbyname", _no_lookup)
    with pytest.raises(ValueError, match=r"adb server argument.*never resolved"):
        resolve_server_address(value, {})
    with pytest.raises(ValueError, match="ADB_SERVER_SOCKET"):
        resolve_server_address(None, {"ADB_SERVER_SOCKET": value})
    assert connections == []


@pytest.mark.parametrize("host", ["localhost", "LocalHost", "LOCALHOST"])
def test_resolve_maps_localhost_without_resolution(
    host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    address = resolve_server_address(f"tcp:{host}:5037", {})
    assert address == ServerAddress("127.0.0.1", 5037)
    assert not address.is_default
    env = {"ADB_SERVER_SOCKET": f"tcp:{host}:6000"}
    assert resolve_server_address(None, env) == ServerAddress("127.0.0.1", 6000)


def test_resolve_accepts_ip_literals() -> None:
    assert resolve_server_address("tcp:192.0.2.7:1", {}).host == "192.0.2.7"
    assert resolve_server_address("tcp:[2001:db8::1]:1", {}).host == "2001:db8::1"


def test_server_address_refuses_a_host_name() -> None:
    with pytest.raises(ValueError, match="never resolved"):
        ServerAddress("adb.example.invalid", 5037)
    assert ServerAddress("localhost", 1).host == "127.0.0.1"


def test_connecting_never_resolves_names(
    fake_adb: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    connections: list[tuple[object, ...]],
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "gethostbyname", _no_lookup)
    client = AdbClient(resolve_server_address(f"tcp:localhost:{fake_adb.port}", {}))
    assert client.server_version() == fake_adb.version
    assert connections == [("127.0.0.1", fake_adb.port)]


def test_connecting_to_an_ipv6_literal_uses_an_ipv6_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connected: list[tuple[object, ...]] = []

    class Refusing:
        def __init__(self, family: int) -> None:
            connected.append(("family", family))

        def settimeout(self, value: float | None) -> None:
            pass

        def connect_ex(self, address: tuple[object, ...]) -> int:
            connected.append(address)
            return errno.ECONNREFUSED

        def close(self) -> None:
            pass

    monkeypatch.setattr(adb, "_new_socket", Refusing)
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    client = AdbClient(ServerAddress("::1", 9), start_server=False, timeout=0.2)
    with pytest.raises(AdbServerUnavailableError):
        client.server_version()
    assert connected == [("family", socket.AF_INET6), ("::1", 9)]


def _fake_if_nametoindex(name: str) -> int:
    if name == "eth0":
        return 7
    raise OSError("no such device")


@pytest.mark.parametrize(
    ("value", "host"),
    [
        ("tcp:[fe80::1%eth0]:5037", "fe80::1%eth0"),
        ("tcp:[fe80::1%3]:5037", "fe80::1%3"),
    ],
)
def test_resolve_accepts_scoped_ipv6(
    value: str, host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "if_nametoindex", _fake_if_nametoindex)
    assert resolve_server_address(value, {}) == ServerAddress(host, 5037)


@pytest.mark.parametrize(("zone", "index"), [("eth0", 7), ("3", 3)])
def test_connecting_to_a_scoped_literal_passes_the_scope_index(
    zone: str, index: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    connected: list[tuple[object, ...]] = []

    class Refusing:
        def __init__(self, family: int) -> None:
            connected.append(("family", family))

        def settimeout(self, value: float | None) -> None:
            pass

        def connect_ex(self, address: tuple[object, ...]) -> int:
            connected.append(address)
            return errno.ECONNREFUSED

        def close(self) -> None:
            pass

    monkeypatch.setattr(adb, "_new_socket", Refusing)
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "if_nametoindex", _fake_if_nametoindex)
    address = resolve_server_address(f"tcp:[fe80::1%{zone}]:9", {})
    client = AdbClient(address, start_server=False, timeout=0.2)
    with pytest.raises(AdbServerUnavailableError):
        client.server_version()
    assert connected == [("family", socket.AF_INET6), ("fe80::1", 9, 0, index)]


@pytest.mark.parametrize(
    ("argument", "env"),
    [
        ("tcp:[fe80::1%vpn0]:5037", {}),
        (None, {"ADB_SERVER_SOCKET": "tcp:[fe80::1%vpn0]:5037"}),
        (None, {"ANDROID_ADB_SERVER_ADDRESS": "[fe80::1%vpn0]"}),
    ],
)
def test_an_interface_that_is_missing_is_a_server_that_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch,
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
    tmp_path: Path,
    argument: str | None,
    env: dict[str, str],
) -> None:
    # The address is well formed; the interface (of a VPN, say) is down.
    interfaces: dict[str, int] = {}

    def lookup(name: str) -> int:
        if name in interfaces:
            return interfaces[name]
        raise OSError("no such device")

    opened: list[object] = []

    class Refusing:
        def __init__(self, family: int) -> None:
            opened.append(family)

        def settimeout(self, value: float | None) -> None:
            pass

        def connect_ex(self, address: tuple[object, ...]) -> int:
            opened.append(address)
            return errno.ECONNREFUSED

        def close(self) -> None:
            pass

    monkeypatch.setattr(adb, "_new_socket", Refusing)
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "if_nametoindex", lookup)
    address = resolve_server_address(argument, env)
    assert address.host == "fe80::1%vpn0"
    client = AdbClient(address, adb_path=tmp_path / ADB_NAME)
    with pytest.raises(AdbServerUnavailableError) as info:
        client.server_version()
    assert "no network interface 'vpn0'" in str(info.value.details["reason"])
    assert info.value.details["address"] == "tcp:[fe80::1%vpn0]:5037"
    assert info.value.details["start_skipped"] == "address_not_default"
    assert opened == []
    assert connections == []
    assert processes == []
    # It is looked up at every connection, so it may come back.
    interfaces["vpn0"] = 9
    with pytest.raises(AdbServerUnavailableError):
        client.server_version()
    assert opened == [socket.AF_INET6, ("fe80::1", 5037, 0, 9)]


def test_start_server_child_environment_has_no_address_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[dict[str, str]] = []

    def fake_run(
        args: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        env = kwargs["env"]
        assert isinstance(env, dict)
        seen.append(env)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(adb.subprocess, "run", fake_run)
    monkeypatch.setenv("ADB_SERVER_SOCKET", "tcp:127.0.0.1:1")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", "1")
    monkeypatch.setenv("ADB_MDNS", "1")
    monkeypatch.setenv("UIPROBE_TEST_KEEP", "yes")
    client = AdbClient(
        ServerAddress("127.0.0.1", unused_port(), is_default=True),
        adb_path=tmp_path / ADB_NAME,
    )
    assert client._run_start_server() is None
    (env,) = seen
    assert not set(env) & {
        "ADB_SERVER_SOCKET",
        "ANDROID_ADB_SERVER_ADDRESS",
        "ANDROID_ADB_SERVER_PORT",
    }
    assert env["ADB_MDNS"] == "0"
    assert env["UIPROBE_TEST_KEEP"] == "yes"


@pytest.mark.parametrize(
    "zone",
    ["a..b", ".a", "a.", "a\x00b", "x" * 64, "e\u0301th0", "\u0663", "a b", "a%b", ""],
)
def test_bad_zone_names_are_rejected_without_any_lookup(
    zone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lookup(name: str) -> int:
        msg = f"if_nametoindex called with {name!r}"
        raise AssertionError(msg)

    monkeypatch.setattr(socket, "if_nametoindex", lookup)
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    with pytest.raises(ValueError, match="ADB_SERVER_SOCKET"):
        resolve_server_address(
            None, {"ADB_SERVER_SOCKET": f"tcp:[fe80::1%{zone}]:5037"}
        )


def test_a_bad_zone_is_named_as_the_reason() -> None:
    expected = (
        "adb server argument: the zone of host 'fe80::1%a!b' is not the name or"
        " number of a network interface"
    )
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        resolve_server_address("tcp:[fe80::1%a!b]:5037", {})


@pytest.mark.parametrize("zone", ["eth0", "wlan0.100", "br-lan_1", "a" * 63, "12"])
def test_well_formed_zone_names_are_accepted_without_any_lookup(
    zone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lookup(name: str) -> int:
        msg = f"if_nametoindex called with {name!r}"
        raise AssertionError(msg)

    monkeypatch.setattr(socket, "if_nametoindex", lookup)
    address = resolve_server_address(f"tcp:[fe80::1%{zone}]:5037", {})
    assert address.host == f"fe80::1%{zone}"


def test_resolve_ipv6() -> None:
    assert resolve_server_address("tcp:[::1]:5037", {}) == ServerAddress("::1", 5037)


@pytest.mark.parametrize(
    "value",
    [
        "127.0.0.1:5037",
        "tcp:127.0.0.1",
        "tcp::5037",
        "tcp:127.0.0.1:",
        "tcp:127.0.0.1:0",
        "tcp:127.0.0.1:65536",
        "tcp:127.0.0.1:abc",
        "tcp:127.0.0.1:-1",
        "tcp:::1:5037",
        "tcp:[::1]5037",
        "tcp:[::1:5037",
        "tcp:[]:5037",
        "tcp:fe80::1%eth0:5037",
        "unix:/tmp/x",
    ],
)
def test_resolve_rejects_invalid_argument(value: str) -> None:
    with pytest.raises(ValueError, match="adb server argument"):
        resolve_server_address(value, {})


def test_resolve_invalid_values_name_their_source() -> None:
    with pytest.raises(ValueError, match="ADB_SERVER_SOCKET"):
        resolve_server_address(None, {"ADB_SERVER_SOCKET": "bad"})
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_PORT"):
        resolve_server_address(None, {"ANDROID_ADB_SERVER_PORT": "99999"})


# --- find_adb ---


ADB_NAME = "adb.exe" if sys.platform == "win32" else "adb"


def make_file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_find_adb_none_found(tmp_path: Path) -> None:
    assert find_adb(None, {"PATH": str(tmp_path)}) is None
    assert find_adb(None, {}) is None


def test_find_adb_argument_wins(tmp_path: Path) -> None:
    arg = make_file(tmp_path / "arg" / ADB_NAME)
    other = make_file(tmp_path / "env" / ADB_NAME)
    env = {"UIPROBE_ADB": str(other), "PATH": str(other.parent)}
    assert find_adb(arg, env, tool_variable="UIPROBE_ADB") == arg
    assert find_adb(str(arg), env, tool_variable="UIPROBE_ADB") == arg


def test_find_adb_environment_before_path(tmp_path: Path) -> None:
    configured = make_file(tmp_path / "env" / ADB_NAME)
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    env = {"UIPROBE_ADB": str(configured), "PATH": str(on_path.parent)}
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == configured
    assert find_adb(None, {"PATH": str(on_path.parent)}) == on_path


def test_find_adb_sdk_directories(tmp_path: Path) -> None:
    name = "adb.exe" if sys.platform == "win32" else "adb"
    home = make_file(tmp_path / "home" / "platform-tools" / name)
    root = make_file(tmp_path / "root" / "platform-tools" / name)
    both = {
        "ANDROID_HOME": str(tmp_path / "home"),
        "ANDROID_SDK_ROOT": str(tmp_path / "root"),
    }
    assert find_adb(None, both) == home
    assert find_adb(None, {"ANDROID_SDK_ROOT": str(tmp_path / "root")}) == root
    missing = {
        "ANDROID_HOME": str(tmp_path / "nowhere"),
        "ANDROID_SDK_ROOT": str(tmp_path / "root"),
    }
    assert find_adb(None, missing) == root


def test_find_adb_windows_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    exe = make_file(tmp_path / "platform-tools" / "adb.exe")
    assert find_adb(None, {"ANDROID_HOME": str(tmp_path)}) == exe


def test_find_adb_invalid_explicit_values(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="adb argument"):
        find_adb(tmp_path / "missing", {})
    with pytest.raises(ValueError, match="adb argument"):
        find_adb(tmp_path, {})
    with pytest.raises(ValueError, match="UIPROBE_ADB"):
        find_adb(
            None,
            {"UIPROBE_ADB": str(tmp_path / "missing")},
            tool_variable="UIPROBE_ADB",
        )


def test_find_adb_empty_environment_values_count_as_unset() -> None:
    assert (
        find_adb(
            None,
            {"UIPROBE_ADB": "", "ADBWIRE_ADB": "", "ANDROID_HOME": ""},
            tool_variable="UIPROBE_ADB",
        )
        is None
    )


def test_find_adb_empty_argument_is_an_error_not_a_search() -> None:
    with pytest.raises(ValueError, match="adb argument"):
        find_adb("", {})


def test_find_adb_reads_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe = make_file(tmp_path / ADB_NAME)
    monkeypatch.setenv("UIPROBE_ADB", str(exe))
    assert find_adb(tool_variable="UIPROBE_ADB") == exe


def test_find_adb_path_wins_over_the_sdk_directories(tmp_path: Path) -> None:
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    make_file(tmp_path / "sdk" / "platform-tools" / ADB_NAME)
    env = {"PATH": str(on_path.parent), "ANDROID_HOME": str(tmp_path / "sdk")}
    assert find_adb(None, env) == on_path


def test_find_adb_searches_every_path_entry_in_order(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    second = make_file(tmp_path / "b" / ADB_NAME)
    make_file(tmp_path / "c" / ADB_NAME)
    path = os.pathsep.join(str(tmp_path / d) for d in ("empty", "b", "c"))
    assert find_adb(None, {"PATH": path}) == second


def test_find_adb_ignores_a_directory_or_non_executable_named_adb(
    tmp_path: Path,
) -> None:
    (tmp_path / "dir" / "adb").mkdir(parents=True)
    plain = tmp_path / "plain" / "adb"
    plain.parent.mkdir()
    plain.write_text("")
    plain.chmod(0o644)
    env = {"PATH": os.pathsep.join([str(tmp_path / "dir"), str(plain.parent)])}
    assert find_adb(None, env) is None


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_find_adb_never_uses_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    # On Windows `shutil.which` looks in the current directory first, so a
    # downloaded folder holding adb.exe could be run by `adb start-server`.
    monkeypatch.setattr(sys, "platform", platform)
    name = "adb.exe" if platform == "win32" else "adb"
    make_file(tmp_path / name)
    monkeypatch.chdir(tmp_path)
    for path in ("", ".", str(Path()), os.pathsep + "bin", "relative/dir"):
        assert find_adb(None, {"PATH": path}) is None


def test_find_adb_skips_relative_entries_but_finds_later_absolute_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_file(tmp_path / "here" / ADB_NAME)
    real = make_file(tmp_path / "real" / ADB_NAME)
    monkeypatch.chdir(tmp_path)
    path = os.pathsep.join(["here", str(real.parent)])
    assert find_adb(None, {"PATH": path}) == real


def test_find_adb_windows_name_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    make_file(tmp_path / "adb.bat")
    exe = make_file(tmp_path / "adb.exe")
    assert find_adb(None, {"PATH": str(tmp_path)}) == exe


def named(value: str, env: dict[str, str]) -> list[Path | None]:
    """What `find_adb` answers when each of its three sources names `value`."""
    return [
        find_adb(value, env),
        find_adb(None, {**env, "UIPROBE_ADB": value}, tool_variable="UIPROBE_ADB"),
        find_adb(None, {**env, "ADBWIRE_ADB": value}),
    ]


def refusals(value: str, env: dict[str, str]) -> list[str]:
    """The messages of the same three calls, each without its source."""
    messages = []
    for source, call in (
        ("adb argument", lambda: find_adb(value, env)),
        (
            "UIPROBE_ADB",
            lambda: find_adb(
                None, {**env, "UIPROBE_ADB": value}, tool_variable="UIPROBE_ADB"
            ),
        ),
        ("ADBWIRE_ADB", lambda: find_adb(None, {**env, "ADBWIRE_ADB": value})),
    ):
        with pytest.raises(ValueError, match=rf"^{source}: ") as info:
            call()
        if source != "adb argument":
            assert isinstance(info.value, AdbVariableError)
            assert info.value.variable == source
        messages.append(str(info.value).removeprefix(f"{source}: "))
    return messages


def test_find_adb_searches_a_bare_name_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The file of that name in the current directory is not the one meant,
    # and a relative or empty PATH entry does not lead to it either.
    here = make_file(tmp_path / "work" / ADB_NAME)
    make_file(here.parent / "bin" / ADB_NAME)
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    monkeypatch.chdir(here.parent)
    path = os.pathsep.join(["", ".", "bin", str(on_path.parent)])
    assert named("adb", {"PATH": path}) == [on_path] * 3
    assert named(ADB_NAME, {"PATH": path}) == [on_path] * 3


def test_find_adb_searches_the_name_that_was_given(tmp_path: Path) -> None:
    suffix = ".exe" if sys.platform == "win32" else ""
    make_file(tmp_path / ADB_NAME)
    other = make_file(tmp_path / f"adb-35{suffix}")
    assert named("adb-35", {"PATH": str(tmp_path)}) == [other] * 3


def test_find_adb_refuses_a_bare_name_that_is_not_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_file(tmp_path / ADB_NAME)
    monkeypatch.chdir(tmp_path)
    sdk = make_file(tmp_path / "sdk" / "platform-tools" / ADB_NAME)
    # It never falls through to the next place: the name was asked for.
    env = {"PATH": "", "ANDROID_HOME": str(sdk.parent.parent)}
    expected = (
        f"no executable {ADB_NAME!r} on PATH (a file in the current directory is"
        f" written with its directory, as in ./{ADB_NAME})"
    )
    assert refusals("adb", env) == [expected] * 3


def test_find_adb_reads_a_name_with_a_directory_as_a_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = make_file(tmp_path / "work" / ADB_NAME)
    below = make_file(tmp_path / "work" / "tools" / ADB_NAME)
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    monkeypatch.chdir(here.parent)
    env = {"PATH": str(on_path.parent)}
    for value, expected in (
        (f"./{ADB_NAME}", here),
        (f"tools/{ADB_NAME}", below),
        (f".{os.sep}{ADB_NAME}", here),
    ):
        for found in named(value, env):
            assert found == expected
            assert found is not None
            assert found.is_absolute()


def test_find_adb_searches_a_path_object_that_lost_its_dot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = make_file(tmp_path / "work" / ADB_NAME)
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    monkeypatch.chdir(here.parent)
    env = {"PATH": str(on_path.parent)}
    # pathlib drops the "./", so this is the bare name.
    assert find_adb(Path(f"./{ADB_NAME}"), env) == on_path
    assert find_adb(f"./{ADB_NAME}", env) == here


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no executable bit")
def test_find_adb_refuses_a_file_that_cannot_be_executed(tmp_path: Path) -> None:
    plain = make_file(tmp_path / "plain" / "adb")
    plain.chmod(0o644)
    good = make_file(tmp_path / "bin" / "adb")
    env = {"PATH": str(good.parent)}
    expected = f"not an executable file: {plain}"
    assert refusals(str(plain), env) == [expected] * 3


@pytest.mark.parametrize("name", ["adb.bat", "adb.cmd", "ADB.BAT", "adb"])
def test_find_adb_takes_only_an_exe_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    script = make_file(tmp_path / "scripts" / name)
    exe = make_file(tmp_path / "bin" / "adb.exe")
    env = {"PATH": str(exe.parent)}
    expected = f"on Windows adb must be an .exe file: {script}"
    assert refusals(str(script), env) == [expected] * 3
    assert named(str(exe), env) == [exe] * 3


def test_find_adb_adds_exe_to_a_bare_name_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    for other in ("adb", "adb.bat", "adb.cmd"):
        make_file(tmp_path / "first" / other)
    exe = make_file(tmp_path / "second" / "adb.exe")
    env = {"PATH": os.pathsep.join(str(tmp_path / d) for d in ("first", "second"))}
    assert named("adb", env) == [exe] * 3
    assert named("adb.exe", env) == [exe] * 3


@pytest.mark.parametrize("name", ["adb.bat", "adb.cmd"])
def test_find_adb_refuses_a_bare_script_name_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    make_file(tmp_path / name)
    expected = f"on Windows adb must be an .exe file: {name}"
    assert refusals(name, {"PATH": str(tmp_path)}) == [expected] * 3


def test_find_adb_accepts_any_case_of_exe_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    exe = make_file(tmp_path / "ADB.EXE")
    assert named(str(exe), {}) == [exe] * 3


def test_find_adb_does_not_use_a_relative_sdk_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_file(tmp_path / "sdk" / "platform-tools" / ADB_NAME)
    make_file(tmp_path / "platform-tools" / ADB_NAME)
    root = make_file(tmp_path / "root" / "platform-tools" / ADB_NAME)
    monkeypatch.chdir(tmp_path)
    for relative in ("sdk", "./sdk", "."):
        assert find_adb(None, {"ANDROID_HOME": relative}) is None
        assert find_adb(None, {"ANDROID_SDK_ROOT": relative}) is None
        # The next variable is still read.
        env = {"ANDROID_HOME": relative, "ANDROID_SDK_ROOT": str(tmp_path / "root")}
        assert find_adb(None, env) == root


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no executable bit")
def test_find_adb_skips_an_sdk_file_that_cannot_be_executed(tmp_path: Path) -> None:
    plain = make_file(tmp_path / "home" / "platform-tools" / "adb")
    plain.chmod(0o644)
    good = make_file(tmp_path / "root" / "platform-tools" / "adb")
    home = {"ANDROID_HOME": str(tmp_path / "home")}
    assert find_adb(None, home) is None
    assert find_adb(None, {"ANDROID_SDK_ROOT": str(tmp_path / "home")}) is None
    assert find_adb(None, home | {"ANDROID_SDK_ROOT": str(tmp_path / "root")}) == good


@pytest.fixture
def unreadable_adb(tmp_path: Path) -> Iterator[Path]:
    """An adb in a directory that this user may not look into."""
    adb = make_file(tmp_path / "closed" / "platform-tools" / ADB_NAME)
    adb.parent.chmod(0)
    try:
        if os.access(adb, os.F_OK):
            pytest.skip("this user can look into every directory")
        yield adb
    finally:
        adb.parent.chmod(0o755)


def test_find_adb_takes_an_unreadable_directory_as_one_without_adb(
    tmp_path: Path, unreadable_adb: Path
) -> None:
    if sys.version_info < (3, 14):
        # Why `find_adb` does not ask `Path.is_file`.
        with pytest.raises(PermissionError):
            unreadable_adb.is_file()
    good = make_file(tmp_path / "bin" / ADB_NAME)
    closed = str(unreadable_adb.parent)
    expected = f"not an existing file: {unreadable_adb}"
    assert refusals(str(unreadable_adb), {"PATH": str(good.parent)}) == [expected] * 3
    assert find_adb(None, {"PATH": closed}) is None
    assert find_adb(None, {"PATH": os.pathsep.join([closed, str(good.parent)])}) == good
    assert find_adb(None, {"ANDROID_HOME": str(unreadable_adb.parents[1])}) is None


def test_argument_type_errors_come_before_any_connection(
    connections: list[tuple[object, ...]],
) -> None:
    with pytest.raises(TypeError):
        resolve_server_address(5037)  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError):
        find_adb(5037)  # ty: ignore[invalid-argument-type]
    assert connections == []


@pytest.mark.parametrize("value", [5037, b"adb", ["adb"]])
def test_find_adb_rejects_a_value_that_is_not_a_path(value: object) -> None:
    with pytest.raises(TypeError):
        find_adb(value, {})  # ty: ignore[invalid-argument-type]


# --- parse_devices_l ---


def test_parse_devices_l_full_line() -> None:
    text = (
        "emulator-5554          device product:sdk model:Pixel_6 device:emu64 "
        "transport_id:1\n"
        "0123456789ABCDEF       device usb:1-1 product:p model:M device:d "
        "transport_id:12\n"
    )
    first, second = parse_devices_l(text)
    assert first == DeviceInfo("emulator-5554", "device", "Pixel_6", "sdk", "emu64", 1)
    assert second.transport_id == 12
    assert second.model == "M"


def test_parse_devices_l_states_with_spaces() -> None:
    text = (
        "abc no permissions (user in plugdev group; are your udev rules wrong?); "
        "see [http://developer.android.com/tools/device.html] usb:1-2 transport_id:5\n"
        "def unauthorized usb:1-3 transport_id:6\n"
        "ghi offline\n"
    )
    first, second, third = parse_devices_l(text)
    assert first.state.startswith("no permissions (user in plugdev group;")
    assert first.state.endswith("device.html]")
    assert first.transport_id == 5
    assert second.state == "unauthorized"
    assert third == DeviceInfo("ghi", "offline")


def test_parse_devices_l_skips_bad_lines_and_unknown_keys() -> None:
    text = "\nlonely\nxyz device model:M color:red transport_id:x\nproduct:a model:b\n"
    assert parse_devices_l(text) == [DeviceInfo("xyz", "device", model="M")]
    assert parse_devices_l("") == []


def test_parse_devices_l_ignores_a_huge_transport_id() -> None:
    # `int()` refuses more than 4300 digits; a bad field must not fail the list.
    text = "abc device model:M transport_id:" + "1" * 5000 + "\n"
    assert parse_devices_l(text) == [DeviceInfo("abc", "device", model="M")]


def test_parse_devices_l_accepts_nine_digit_transport_ids_only() -> None:
    (ok,) = parse_devices_l("a device transport_id:123456789\n")
    (long,) = parse_devices_l("a device transport_id:1234567890\n")
    assert (ok.transport_id, long.transport_id) == (123456789, None)


def test_parse_devices_l_an_unknown_key_before_product_does_not_join_the_state() -> (
    None
):
    text = "abc device future_key:1 product:p model:M device:d transport_id:3\n"
    assert parse_devices_l(text) == [DeviceInfo("abc", "device", "M", "p", "d", 3)]


def test_parse_devices_l_keeps_the_whole_multi_word_state() -> None:
    state = (
        "no permissions (missing udev rules? user is in the plugdev group); "
        "see [http://developer.android.com/tools/device.html]"
    )
    (listed,) = parse_devices_l(f"abc {state} usb:1-2 unknown_x:y transport_id:5\n")
    assert listed.state == state
    assert listed.transport_id == 5


def test_parse_devices_l_accepts_the_no_serial_placeholder() -> None:
    text = (
        "(no serial number)     no permissions (user is in the plugdev group); "
        "see [http://developer.android.com/tools/device.html] usb:1-1 "
        "transport_id:2\n"
        "(no serial number)     offline\n"
    )
    first, second = parse_devices_l(text)
    assert first.serial == "(no serial number)"
    assert first.state.startswith("no permissions (")
    assert first.transport_id == 2
    assert second == DeviceInfo("(no serial number)", "offline")


def test_parse_devices_l_no_serial_placeholder_needs_a_state() -> None:
    assert parse_devices_l("(no serial number)\n") == []


# --- quote_args ---


def test_quote_args() -> None:
    assert quote_args("echo", "a b", "c'd") == "echo 'a b' 'c'\"'\"'d'"
    assert quote_args() == ""


# --- protocol against the fake server ---


def test_server_version(fake_adb: FakeAdbServer) -> None:
    assert client_for(fake_adb).server_version() == 41
    fake_adb.version = 0xABCD
    assert client_for(fake_adb).server_version() == 0xABCD
    assert fake_adb.requests == ["host:version"] * 2


def test_devices(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("emu-1", model="Pixel", transport_id=2)
    fake_adb.add_device("usb-1", "unauthorized")
    assert client_for(fake_adb).devices() == [
        DeviceInfo("emu-1", "device", model="Pixel", transport_id=2),
        DeviceInfo("usb-1", "unauthorized"),
    ]


def test_shell_and_exec_use_one_connection_per_request(
    fake_adb: FakeAdbServer, connections: list[tuple[object, ...]]
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "echo hi", b"hi\n")
    fake_adb.on_exec("d1", "cat f", b"\x00\xff\n")
    client = client_for(fake_adb)
    assert client.shell("d1", "echo hi") == b"hi\n"
    assert client.exec_out("d1", "cat f") == b"\x00\xff\n"
    assert fake_adb.requests == [
        "host:transport:d1",
        "shell:echo hi",
        "host:transport:d1",
        "exec:cat f",
    ]
    assert len(connections) == 2
    assert {c[0] for c in connections} == {"127.0.0.1"}


def test_non_ascii_command_length_is_in_bytes(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "echo 日本語", "日本語\n".encode())
    assert client_for(fake_adb).shell("d1", "echo 日本語") == "日本語\n".encode()


@pytest.mark.parametrize(
    ("state", "error"),
    [("offline", DeviceOfflineError), ("unauthorized", DeviceUnauthorizedError)],
)
def test_transport_states_map_to_errors(
    fake_adb: FakeAdbServer, state: str, error: type[Exception]
) -> None:
    fake_adb.add_device("d1", state)
    with pytest.raises(error):
        client_for(fake_adb).shell("d1", "id")


def test_transport_not_found(fake_adb: FakeAdbServer) -> None:
    with pytest.raises(DeviceNotFoundError) as info:
        client_for(fake_adb).shell("ghost", "id")
    assert info.value.details["serial"] == "ghost"


def test_transport_other_failure_is_adb_error(fake_adb: FakeAdbServer) -> None:
    fake_adb.fail_request("host:transport:d1", "protocol fault")
    with pytest.raises(AdbError) as info:
        client_for(fake_adb).shell("d1", "id")
    assert type(info.value) is AdbError
    assert info.value.details == {
        "request": "host:transport:d1",
        "message": "protocol fault",
    }


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("device 'D1' Not Found", DeviceNotFoundError),
        ("no devices/emulators found", DeviceNotFoundError),
        (
            "device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set",
            DeviceUnauthorizedError,
        ),
        ("device  offline\n", DeviceOfflineError),
        ("more than one device/emulator", AdbError),
        ("日本語: \x1b[31m", AdbError),
    ],
)
def test_the_text_of_a_refused_transport_is_kept_as_it_was_sent(
    fake_adb: FakeAdbServer, text: str, error: type[AdbwireError]
) -> None:
    # A caller can tell cases apart that adbwire's own classes do not.
    fake_adb.fail_request("host:transport:d1", text)
    with pytest.raises(error) as info:
        client_for(fake_adb).shell("d1", "id")
    assert type(info.value) is error
    assert info.value.details["message"] == text


def test_fail_on_host_request_and_service(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.fail_request("host:version", "no")
    fake_adb.on_shell("d1", "bad", Fail("closed"))
    client = client_for(fake_adb)
    with pytest.raises(AdbError) as info:
        client.server_version()
    assert info.value.details == {"request": "host:version", "message": "no"}
    with pytest.raises(AdbError) as info:
        client.shell("d1", "bad")
    assert info.value.details == {"request": "shell:bad", "message": "closed"}


@pytest.mark.parametrize(
    "raw",
    [
        b"OKA",
        b"OKAY",
        b"OKAY00",
        b"OKAY0004",
        b"OKAY0004ab",
        b"OKAYzzzz",
        b"OKAY+004abcd",
        b"OKAY0x04abcd",
        b"WHAT0000",
        b"FAIL",
        b"FAIL00",
        b"FAILxxxx",
        b"",
        b"\xff\xfe\x00\x01garbage",
    ],
)
def test_broken_responses_raise_adb_error(fake_adb: FakeAdbServer, raw: bytes) -> None:
    fake_adb.send_raw("host:devices-l", raw)
    with pytest.raises(AdbError):
        client_for(fake_adb).devices()


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"FAIL0005a\xff\xfeb\n", "a\ufffd\ufffdb\n"),
        (b"FAIL0000", ""),
        (b"FAILzzzz", None),  # no length
        (b"FAIL0010cut", None),
        (b"FAIL", None),
    ],
)
def test_the_text_of_a_fail_is_there_only_when_all_of_it_came(
    fake_adb: FakeAdbServer, raw: bytes, message: str | None
) -> None:
    fake_adb.send_raw("host:devices-l", raw)
    with pytest.raises(AdbError) as info:
        client_for(fake_adb).devices()
    assert info.value.details.get("message") == message


def test_invalid_version_payload(fake_adb: FakeAdbServer) -> None:
    fake_adb.send_raw("host:version", b"OKAY0004zzzz")
    with pytest.raises(AdbError, match="version"):
        client_for(fake_adb).server_version()


def test_broken_response_in_the_middle_of_a_transport(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")
    fake_adb.send_raw("host:transport:d1", b"OK")
    with pytest.raises(AdbError):
        client_for(fake_adb).shell("d1", "id")


def test_unknown_service_status(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.send_raw("shell:id", b"NOPE")
    with pytest.raises(AdbError, match="unknown status"):
        client_for(fake_adb).shell("d1", "id")


def test_read_timeout_after_connecting(fake_adb: FakeAdbServer) -> None:
    fake_adb.stall("host:version")
    client = AdbClient(
        ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2, start_server=False
    )
    with pytest.raises(AdbError, match="timed out"):
        client.server_version()


def test_output_size_limit(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_exec("d1", "cat big", b"x" * 1000)
    fake_adb.on_exec("d1", "cat ok", b"x" * 100)
    monkeypatch.setattr(adb, "MAX_OUTPUT_BYTES", 500)
    client = client_for(fake_adb)
    assert client.exec_out("d1", "cat ok") == b"x" * 100
    with pytest.raises(AdbError, match="larger than"):
        client.exec_out("d1", "cat big")


def test_request_too_long() -> None:
    with FakeAdbServer() as server:
        server.add_device("d1")
        client = client_for(server)
        with pytest.raises(ValueError, match="too long"):
            client.shell("d1", "x" * 70000)


def test_sockets_are_closed(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_adb.add_device("d1")
    created: list[socket.socket] = []
    real = adb._new_socket

    def spy(family: socket.AddressFamily) -> socket.socket:
        sock = real(family)
        created.append(sock)
        return sock

    monkeypatch.setattr(adb, "_new_socket", spy)
    client = client_for(fake_adb)
    client.server_version()
    client.devices()
    client.shell("d1", "id")
    fake_adb.fail_request("host:version", "x")
    with pytest.raises(AdbError):
        client.server_version()
    assert len(created) == 4
    assert all(sock.fileno() == -1 for sock in created)


# --- framing, short reads, timeouts ---


def test_requests_are_framed_with_four_hex_digits(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    client = client_for(fake_adb)
    client.server_version()
    client.shell("d1", "id")
    assert fake_adb.wire == [
        b"000chost:version",
        b"0011host:transport:d1",
        b"0008shell:id",
    ]


def test_replies_arriving_one_byte_at_a_time(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1", model="M")
    fake_adb.on_shell("d1", "id", b"uid=0(root)\n")
    fake_adb.chunk_size = 1
    client = client_for(fake_adb)
    assert client.server_version() == 41
    assert [d.serial for d in client.devices()] == ["d1"]
    assert client.shell("d1", "id") == b"uid=0(root)\n"


def test_output_arriving_in_pieces_with_pauses(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_exec("d1", "cat x", Trickle(b"0123456789", chunk_size=3, delay=0.02))
    assert client_for(fake_adb).exec_out("d1", "cat x") == b"0123456789"


def test_stall_in_the_middle_of_the_output_is_an_adb_error(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "slow", Stall(prefix=b"partial"))
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2)
    with pytest.raises(AdbError, match="timed out reading output") as info:
        client.shell("d1", "slow")
    assert info.value.details == {
        "reason": "timeout",
        "request": "shell:slow",
        "stage": "output",
        "timeout_seconds": 0.2,
    }


def test_a_slow_command_is_a_silence_after_okay(fake_adb: FakeAdbServer) -> None:
    # Real adb answers OKAY at once; a slow command only delays its output.
    fake_adb.add_device("d1")

    slow = Trickle(b"done", chunk_size=4, lead=0.5)

    fake_adb.on_shell("d1", "slow", slow)
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2)
    with pytest.raises(AdbError, match="timed out reading output"):
        client.shell("d1", "slow")


def test_per_call_timeout_outlasts_the_client_timeout(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")

    slow = Trickle(b"done", chunk_size=4, lead=0.5)

    fake_adb.on_shell("d1", "slow", slow)
    fake_adb.on_exec("d1", "slow", slow)
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2)
    assert client.shell("d1", "slow", timeout=5) == b"done"
    assert client.exec_out("d1", "slow", timeout=5) == b"done"


def test_per_call_timeout_can_be_shorter_and_does_not_stick(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "slow", Stall())
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=5)
    started = time.monotonic()
    with pytest.raises(AdbError, match="timed out reading output"):
        client.shell("d1", "slow", timeout=0.2)
    assert time.monotonic() - started < 3
    fake_adb.on_shell("d1", "fast", b"ok")
    assert client.shell("d1", "fast") == b"ok"


def test_handshake_timeout_is_marked_as_a_timeout(fake_adb: FakeAdbServer) -> None:
    fake_adb.stall("host:version")
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2)
    with pytest.raises(AdbError) as info:
        client.server_version()
    # No "stage": the timeout hit the handshake, not a service's output.
    assert info.value.details == {
        "reason": "timeout",
        "request": "host:version",
        "timeout_seconds": 0.2,
    }


def test_output_timeout_reports_the_timeout_in_effect(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "slow", Stall())
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=5)
    started = time.perf_counter()
    with pytest.raises(AdbError) as info:
        client.shell("d1", "slow", timeout=0.3)
    assert info.value.details["reason"] == "timeout"
    assert info.value.details["stage"] == "output"
    assert info.value.details["timeout_seconds"] == 0.3
    assert time.perf_counter() - started < 5


def test_a_stalled_shell_okay_is_a_handshake_timeout(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.stall("shell:slow")
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.2)
    with pytest.raises(AdbError) as info:
        client.shell("d1", "slow", timeout=5)
    assert info.value.details["reason"] == "timeout"
    assert info.value.details["request"] == "shell:slow"
    assert info.value.details["timeout_seconds"] == 0.2
    assert "stage" not in info.value.details


class _CountingSocket:
    """Wraps a socket and counts the `recv` calls that returned data."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self.data_reads = 0

    def recv(self, size: int) -> bytes:
        data = self._sock.recv(size)
        self.data_reads += bool(data)
        return data

    def __enter__(self) -> _CountingSocket:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._sock.close()

    def __getattr__(self, name: str) -> object:
        return getattr(self._sock, name)


def test_a_response_arriving_in_separate_segments_is_reassembled(
    fake_adb: FakeAdbServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_adb.add_device("d1", model="Pixel_8", product="sdk", device="emu")
    fake_adb.chunk_size = 4
    fake_adb.chunk_delay = 0.01
    client = client_for(fake_adb)
    wrappers: list[_CountingSocket] = []
    real_open = client._open

    def counting_open() -> socket.socket:
        wrappers.append(_CountingSocket(real_open()))
        return cast("socket.socket", wrappers[-1])

    monkeypatch.setattr(client, "_open", counting_open)
    (listed,) = client.devices()
    assert listed == DeviceInfo("d1", "device", "Pixel_8", "sdk", "emu")
    # About 80 bytes in 4-byte writes, 10 ms apart, with TCP_NODELAY on the
    # server: they cannot all have been read by a handful of recv calls.
    assert wrappers[0].data_reads >= 8


class _ChunkedSocket:
    """A socket stand-in whose `recv` returns at most `size` bytes per call."""

    def __init__(self, data: bytes, size: int) -> None:
        self._data = data
        self._size = size
        self.reads = 0

    def settimeout(self, value: float | None) -> None:
        pass

    def gettimeout(self) -> float | None:
        return None

    def recv(self, limit: int) -> bytes:
        self.reads += 1
        chunk = self._data[: min(limit, self._size)]
        self._data = self._data[len(chunk) :]
        return chunk


def test_length_prefixed_and_eof_reads_join_many_recv_calls() -> None:
    fake = _ChunkedSocket(b"000bhello world", 2)
    sock = cast("socket.socket", fake)
    assert adb._read_length_prefixed(sock, "host:x") == b"hello world"
    assert fake.reads >= 8
    tail = _ChunkedSocket(b"0123456789", 3)
    assert adb._read_to_eof(cast("socket.socket", tail), "shell:x") == b"0123456789"
    assert tail.reads == 5


class _BrokenSocket:
    """A socket stand-in whose calls fail with `error`."""

    def __init__(self, error: OSError) -> None:
        self._error = error

    def sendall(self, _data: bytes) -> None:
        raise self._error

    def settimeout(self, value: float | None) -> None:
        pass

    def gettimeout(self) -> float | None:
        return None

    def recv(self, _size: int) -> bytes:
        raise self._error


def broken(error: OSError) -> socket.socket:
    return cast("socket.socket", _BrokenSocket(error))


def test_send_failure_is_an_adb_error() -> None:
    with pytest.raises(AdbError, match="sending to the adb server failed") as info:
        adb._send_request(broken(BrokenPipeError("pipe")), "host:version")
    assert info.value.details == {"request": "host:version"}


def test_receive_failure_in_a_handshake_is_an_adb_error() -> None:
    with pytest.raises(AdbError, match="connection to the adb server failed"):
        adb._read_exact(broken(ConnectionResetError("reset")), 4)


def test_receive_failure_while_reading_output_is_an_adb_error() -> None:
    with pytest.raises(AdbError, match="connection to the adb server failed") as info:
        adb._read_to_eof(broken(ConnectionResetError("reset")), "shell:id")
    assert info.value.details == {"request": "shell:id"}


def test_connection_reset_by_the_server_is_an_adb_error(
    fake_adb: FakeAdbServer,
) -> None:
    fake_adb.add_device("d1")
    fake_adb.reset("shell:id")
    with pytest.raises(AdbError):
        client_for(fake_adb).shell("d1", "id")


# --- unavailable server and start-server ---


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adb, "START_RETRY_SECONDS", 0.2)
    monkeypatch.setattr(adb, "START_RETRY_INTERVAL", 0.02)


def default_at(
    monkeypatch: pytest.MonkeyPatch, port: int | None = None
) -> ServerAddress:
    """Make `port` (by default one nothing listens on) that of the default
    server, the only one a client may start."""
    address = ServerAddress(
        "127.0.0.1", unused_port() if port is None else port, is_default=True
    )
    monkeypatch.setattr(adb, "DEFAULT_SERVER", address)
    return address


def test_a_client_needs_an_address(connections: list[tuple[object, ...]]) -> None:
    with pytest.raises(TypeError, match="address"):
        AdbClient()  # ty: ignore[missing-argument]
    assert connections == []


@pytest.mark.parametrize("value", ["adb", "./adb", "tools/adb"])
def test_a_client_refuses_a_relative_adb_path(
    value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Refused even though the file exists, and whether or not adb may be run.
    monkeypatch.chdir(tmp_path)
    make_file(tmp_path / value)
    address = ServerAddress("127.0.0.1", unused_port(), is_default=True)
    for start_server in (True, False):
        with pytest.raises(ValueError, match="adb_path must be an absolute path"):
            AdbClient(address, adb_path=Path(value), start_server=start_server)


@pytest.mark.parametrize(
    "name", ["adb.cmd", "adb.bat", "ADB.BAT", "adb", "adb.exe.cmd"]
)
def test_a_client_takes_only_an_exe_on_windows(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = make_file(tmp_path / name)
    expected = f"adb_path: on Windows adb must be an .exe file: {script}"
    monkeypatch.setattr(sys, "platform", "win32")
    for start_server in (True, False):
        with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
            AdbClient(DEFAULT_SERVER, adb_path=script, start_server=start_server)
    for accepted in ("adb.exe", "ADB.EXE", "other.exe"):
        AdbClient(DEFAULT_SERVER, adb_path=tmp_path / accepted)


def test_a_client_runs_the_path_it_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Renamed(Path):
        def __str__(self) -> str:
            return super().__str__().replace("adb.exe", "adb.cmd")

    runs: list[list[str]] = []

    def fake_run(
        args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        runs.append(args)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(adb.subprocess, "run", fake_run)
    client = AdbClient(DEFAULT_SERVER, adb_path=Renamed(tmp_path / "adb.exe"))
    assert client._run_start_server() is None
    assert runs == [[str(tmp_path / "adb.exe"), "start-server"]]


def test_a_client_takes_any_name_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    for name in ("adb", "adb.sh", "my-adb"):
        AdbClient(DEFAULT_SERVER, adb_path=tmp_path / name)


def test_unavailable_without_adb_path(monkeypatch: pytest.MonkeyPatch) -> None:
    address = default_at(monkeypatch)
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address).server_version()
    assert info.value.details["address"] == str(address)
    assert info.value.details["start_attempted"] is False
    assert info.value.details["start_skipped"] == "adb_not_found"
    assert "reason" in info.value.details


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
@pytest.mark.parametrize(
    ("is_default", "start_server", "use_path"),
    [(False, True, True), (True, False, True), (True, True, False)],
)
def test_start_server_conditions_not_met(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    is_default: bool,
    start_server: bool,
    use_path: bool,
) -> None:
    script, log = recording_adb(tmp_path)
    default = default_at(monkeypatch)
    address = dataclasses.replace(default, is_default=is_default)
    client = AdbClient(
        address, adb_path=script if use_path else None, start_server=start_server
    )
    with pytest.raises(AdbServerUnavailableError) as info:
        client.devices()
    assert info.value.details["start_attempted"] is False
    assert not log.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_start_server_runs_once_per_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, log = recording_adb(tmp_path)
    address = default_at(monkeypatch)
    client = AdbClient(address, adb_path=script)
    for _ in range(2):
        with pytest.raises(AdbServerUnavailableError) as info:
            client.devices()
        assert info.value.details["start_attempted"] is True
    assert log.read_text().splitlines() == ["start-server"]


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_start_server_failing_exit_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, log = recording_adb(tmp_path, exit_code=1)
    address = default_at(monkeypatch)
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address, adb_path=script).devices()
    assert "status 1" in str(info.value.details["reason"])
    assert info.value.details["start_exit_status"] == 1
    # It printed nothing.
    assert "start_output" not in info.value.details
    assert log.exists()


@pytest.mark.parametrize(
    ("change", "started"),
    [({}, True), ({"port": 2}, False), ({"host": "::1"}, False)],
)
def test_only_the_default_address_itself_starts_a_server(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    change: dict[str, Any],
    started: bool,  # noqa: FBT001
) -> None:
    def refused(_client: AdbClient) -> socket.socket:
        raise ConnectionRefusedError

    start = StartServer(1)
    monkeypatch.setattr(adb.subprocess, "run", start)
    monkeypatch.setattr(AdbClient, "_open", refused)
    # A copy keeps the mark; only an equal one is the default address.
    address = dataclasses.replace(default_at(monkeypatch, 1), **change)
    assert address.is_default
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address, adb_path=tmp_path / ADB_NAME).devices()
    assert info.value.details["start_attempted"] is started
    skipped = None if started else "address_not_default"
    assert info.value.details.get("start_skipped") == skipped
    assert start.runs == int(started)


class StartServer:
    """Stands in for ``subprocess.run``: a fixed answer of adb, and what it
    does first (`before`)."""

    def __init__(
        self,
        returncode: int,
        stderr: bytes = b"",
        stdout: bytes = b"",
        before: Callable[[], object] = lambda: None,
    ) -> None:
        self.answer = (returncode, stdout, stderr)
        self.before = before
        self.runs = 0

    def __call__(
        self, args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        self.runs += 1
        self.before()
        return subprocess.CompletedProcess(args, *self.answer)


def failed_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, start: StartServer
) -> AdbServerUnavailableError:
    """The error of a request whose ``adb start-server`` answers `start`."""
    monkeypatch.setattr(adb.subprocess, "run", start)
    address = default_at(monkeypatch)
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address, adb_path=tmp_path / ADB_NAME).devices()
    assert start.runs == 1
    return info.value


def test_a_failed_start_keeps_what_adb_printed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    connections: list[tuple[object, ...]],
) -> None:
    printed = (
        b"* daemon not running; starting now at tcp:5037\n"
        b"ADB server didn't ACK\r\n\x1b[31m\xff \xe6\x97\xa5\n"
    )
    start = StartServer(1, stderr=printed, stdout=b"and this\n")
    error = failed_start(monkeypatch, tmp_path, start)
    address = error.details["address"]
    assert error.details == {
        "address": address,
        "start_attempted": True,
        "reason": "adb start-server exited with status 1",
        "start_exit_status": 1,
        "start_output": (
            "* daemon not running; starting now at tcp:5037\\nADB server didn't"
            " ACK\\r\\n\\x1b[31m\\ufffd \\u65e5\\n\\nand this"
        ),
    }
    # Not in the message, which people paste and tools log.
    assert error.message == f"adb server is unavailable at {address}"
    # One look before the start and one after it; no waiting.
    assert len(connections) == 2


def test_what_adb_printed_is_cut_at_200_characters(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    start = StartServer(255, stderr=b"\n" + b"x" * 199 + b"yz" * 5000)
    details = failed_start(monkeypatch, tmp_path, start).details
    assert details["start_exit_status"] == 255
    assert details["start_output"] == "x" * 199 + "y"


def test_what_adb_printed_is_cut_before_it_is_escaped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    start = StartServer(1, stderr=b"\x1b" * 201)
    details = failed_start(monkeypatch, tmp_path, start).details
    assert details["start_output"] == "\\x1b" * 200


def test_a_server_started_by_another_program_meanwhile_is_used(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    port = unused_port()
    server = FakeAdbServer(port=port)
    start = StartServer(1, stderr=b"cannot bind listener", before=server.start)
    monkeypatch.setattr(adb.subprocess, "run", start)
    client = AdbClient(
        default_at(monkeypatch, port),
        adb_path=tmp_path / ADB_NAME,
    )
    try:
        assert client.server_version() == 41
        assert client.server_version() == 41
    finally:
        server.stop()
    assert start.runs == 1


def test_an_adb_that_does_not_end_is_not_followed_by_another_look(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    connections: list[tuple[object, ...]],
) -> None:
    def hang() -> None:
        raise subprocess.TimeoutExpired(["adb", "start-server"], 30)

    details = failed_start(monkeypatch, tmp_path, StartServer(0, before=hang)).details
    assert "could not run" in str(details["reason"])
    assert "start_exit_status" not in details
    assert len(connections) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_adb_gets_no_standard_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The read ends at once, with nothing: the input is empty.
    script = tmp_path / "adb"
    script.write_text('#!/bin/sh\nread line\necho "read $? [$line]" >&2\nexit 1\n')
    script.chmod(0o755)
    address = default_at(monkeypatch)
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address, adb_path=script).devices()
    assert info.value.details["start_output"] == "read 1 []"


def test_start_server_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = default_at(monkeypatch)
    client = AdbClient(address, adb_path=tmp_path / "missing" / ADB_NAME)
    with pytest.raises(AdbServerUnavailableError) as info:
        client.devices()
    assert info.value.details["start_attempted"] is True
    assert "could not run" in str(info.value.details["reason"])


def test_start_server_then_connect(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    port = unused_port()
    server = FakeAdbServer(port=port)
    calls: list[list[str]] = []

    def fake_run(
        args: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append(args)
        assert kwargs["check"] is False
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["capture_output"] is True
        assert kwargs["timeout"] == 30
        assert "shell" not in kwargs
        env = kwargs["env"]
        assert isinstance(env, dict)
        assert env["ADB_MDNS"] == "0"
        assert env["PATH"] == os.environ["PATH"]
        assert not set(env) & {
            "ADB_SERVER_SOCKET",
            "ANDROID_ADB_SERVER_ADDRESS",
            "ANDROID_ADB_SERVER_PORT",
        }
        server.start()
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(adb.subprocess, "run", fake_run)
    adb_path = tmp_path / ADB_NAME
    client = AdbClient(default_at(monkeypatch, port), adb_path=adb_path)
    try:
        assert client.server_version() == 41
        assert client.server_version() == 41
    finally:
        server.stop()
    assert calls == [[str(adb_path), "start-server"]]


def test_retry_keeps_trying_until_the_server_listens(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    connections: list[tuple[object, ...]],
) -> None:
    # The server starts listening in the client's first pause after a
    # refused retry, so the sequence does not depend on how fast the system
    # refuses a connection: one refused attempt before start-server, one
    # refused retry, then the retry that reaches the server.
    monkeypatch.setattr(adb, "START_RETRY_SECONDS", 10.0)
    port = unused_port()
    server = FakeAdbServer(port=port)
    attempts_before_start: list[int] = []
    pauses: list[float] = []

    def fake_run(
        args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        attempts_before_start.append(len(connections))
        return subprocess.CompletedProcess(args, 0, b"", b"")

    def pause(seconds: float) -> None:
        if not pauses:
            server.start()
        pauses.append(seconds)
        time.sleep(seconds)

    monkeypatch.setattr(adb.subprocess, "run", fake_run)
    monkeypatch.setattr(
        adb,
        "time",
        types.SimpleNamespace(
            monotonic=time.monotonic, perf_counter=time.perf_counter, sleep=pause
        ),
    )
    client = AdbClient(
        default_at(monkeypatch, port),
        adb_path=tmp_path / ADB_NAME,
    )
    try:
        assert client.server_version() == 41
    finally:
        server.stop()
    target = ("127.0.0.1", port)
    assert attempts_before_start == [1]
    assert connections == [target, target, target]
    assert pauses == [adb.START_RETRY_INTERVAL]


def test_retry_gives_up_after_the_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_run(
        args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(adb.subprocess, "run", fake_run)
    address = default_at(monkeypatch)
    with pytest.raises(AdbServerUnavailableError) as info:
        AdbClient(address, adb_path=tmp_path / ADB_NAME).devices()
    assert "did not come up" in str(info.value.details["reason"])
    assert info.value.details["start_attempted"] is True


@pytest.mark.parametrize(
    ("address_is_default", "start_server", "adb_path", "skipped", "hint"),
    [
        (True, False, ADB_NAME, "disabled", "disabled"),
        (False, True, ADB_NAME, "address_not_default", "address you chose"),
        (
            True,
            True,
            None,
            "adb_not_found",
            "install platform-tools or set ADBWIRE_ADB)",
        ),
    ],
)
def test_unavailable_says_why_the_server_was_not_started(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    address_is_default: bool,
    start_server: bool,
    adb_path: str | None,
    skipped: str,
    hint: str,
) -> None:
    default = default_at(monkeypatch)
    address = dataclasses.replace(default, is_default=address_is_default)
    client = AdbClient(
        address,
        adb_path=None if adb_path is None else tmp_path / adb_path,
        start_server=start_server,
    )
    with pytest.raises(AdbServerUnavailableError) as info:
        client.devices()
    assert info.value.details["start_skipped"] == skipped
    assert hint in info.value.message
    assert str(address) in info.value.message


@pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script")
def test_unavailable_after_a_failed_start_has_no_skip_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, _log = recording_adb(tmp_path, exit_code=1)
    address = default_at(monkeypatch)
    client = AdbClient(address, adb_path=script)
    for _ in range(2):  # the second call finds the one attempt already used
        with pytest.raises(AdbServerUnavailableError) as info:
            client.devices()
        assert "start_skipped" not in info.value.details
        assert info.value.message == f"adb server is unavailable at {address}"


def test_connects_only_to_the_configured_address(
    fake_adb: FakeAdbServer, connections: list[tuple[object, ...]]
) -> None:
    client_for(fake_adb).server_version()
    assert [c[:2] for c in connections] == [("127.0.0.1", fake_adb.port)]


# --- waiting in slices: Ctrl+C within about a second, same timeout semantics ---


@pytest.fixture
def python_sigint():
    """Make sure Python handles SIGINT, which interrupt_main needs."""
    old = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, old)


class _Interrupter:
    """Interrupt the main thread once `entered` is set (Ctrl+C on Windows).

    interrupt_main sets a flag the main thread only sees when its blocking
    call returns, which is how Ctrl+C behaves on Windows. The stubbed wait sets
    `entered` when it begins, so the interrupt cannot land anywhere else
    however the threads are scheduled. `watchdog` only bounds how long the
    helper thread lives if the wait is never entered.
    """

    def __init__(self, entered: threading.Event, watchdog: float = 30.0) -> None:
        self.entered = entered
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(watchdog,), daemon=True)
        self._thread.start()

    def _run(self, watchdog: float) -> None:
        if self.entered.wait(watchdog) and not self._cancelled.is_set():
            _thread.interrupt_main()

    def cancel(self) -> None:
        self._cancelled.set()
        self.entered.set()  # releases the helper thread without interrupting
        self._thread.join(5)


def _recv_entered_when(monkeypatch, entered: threading.Event, size: int | None):
    """Set `entered` when `adb._recv` starts a read (of `size`, if given)."""
    real = adb._recv

    def wrapper(sock: socket.socket, n: int) -> bytes:
        if size is None or n == size:
            entered.set()
        return real(sock, n)

    monkeypatch.setattr(adb, "_recv", wrapper)


@pytest.mark.usefixtures("python_sigint")
def test_interrupt_arrives_while_a_read_is_stalled(
    fake_adb: FakeAdbServer, monkeypatch
) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "slow", Stall())
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=60)
    entered = threading.Event()
    _recv_entered_when(monkeypatch, entered, 65536)  # the output read
    interrupter = _Interrupter(entered)
    started = time.perf_counter()
    try:
        with pytest.raises(KeyboardInterrupt):
            client.shell("d1", "slow", timeout=60)
    finally:
        interrupter.cancel()
    assert entered.is_set()
    assert time.perf_counter() - started < 5


@pytest.mark.usefixtures("python_sigint")
def test_interrupt_arrives_while_the_handshake_is_stalled(
    fake_adb: FakeAdbServer, monkeypatch
) -> None:
    fake_adb.stall("host:version")
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=60)
    entered = threading.Event()
    _recv_entered_when(monkeypatch, entered, None)  # the first read stalls
    interrupter = _Interrupter(entered)
    started = time.perf_counter()
    try:
        with pytest.raises(KeyboardInterrupt):
            client.server_version()
    finally:
        interrupter.cancel()
    assert entered.is_set()
    assert time.perf_counter() - started < 5


def test_a_timeout_shorter_than_a_slice_is_honoured(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1")
    fake_adb.on_shell("d1", "slow", Stall())
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=5)
    started = time.perf_counter()
    with pytest.raises(AdbError) as info:
        client.shell("d1", "slow", timeout=0.05)
    assert info.value.details["timeout_seconds"] == 0.05
    assert time.perf_counter() - started < adb.WAIT_SLICE * 4 + 2


def test_data_trickling_within_the_timeout_does_not_time_out(
    fake_adb: FakeAdbServer,
) -> None:
    # 12 pieces 0.1 s apart take longer than the 0.4 s timeout in total, but
    # the silence between pieces never reaches it.
    fake_adb.add_device("d1")
    data = b"0123456789ab"
    fake_adb.on_exec("d1", "cat x", Trickle(data, chunk_size=1, delay=0.1))
    client = AdbClient(ServerAddress("127.0.0.1", fake_adb.port), timeout=0.4)
    assert client.exec_out("d1", "cat x") == data


class _SlicingSocket:
    """A socket stub whose recv always runs into the timeout it was given."""

    def __init__(self, timeout: float) -> None:
        self.timeout: float | None = timeout
        self.set_to: list[float | None] = []

    def settimeout(self, value: float | None) -> None:
        self.timeout = value
        self.set_to.append(value)

    def gettimeout(self) -> float | None:
        return self.timeout

    def recv(self, _size: int) -> bytes:
        msg = "timed out"
        raise TimeoutError(msg)


def _recv_until_timeout(timeout: float) -> _SlicingSocket:
    sock = _SlicingSocket(timeout)
    with pytest.raises(TimeoutError):
        adb._recv(cast("socket.socket", sock), 1)
    return sock


def test_a_timeout_shorter_than_a_slice_is_never_waited_past() -> None:
    sock = _recv_until_timeout(0.05)
    *slices, restored = sock.set_to
    assert slices
    assert all(s is not None and 0 < s <= 0.05 for s in slices)
    assert restored == 0.05
    assert sock.gettimeout() == 0.05


def test_a_longer_timeout_is_waited_in_slices() -> None:
    sock = _recv_until_timeout(1.0)
    *slices, restored = sock.set_to
    assert len(slices) >= 2
    assert all(s is not None and 0 < s <= adb.WAIT_SLICE for s in slices)
    assert restored == 1.0


def test_recv_with_no_timeout_still_waits_in_slices() -> None:
    class _Once(_SlicingSocket):
        calls = 0

        def recv(self, _size: int) -> bytes:
            self.calls += 1
            if self.calls < 3:
                msg = "timed out"
                raise TimeoutError(msg)
            return b"x"

    sock = _Once(0.0)
    sock.timeout = None
    assert adb._recv(cast("socket.socket", sock), 1) == b"x"
    assert sock.set_to[:-1] == [adb.WAIT_SLICE] * 3
    assert sock.gettimeout() is None


def test_a_real_etimedout_is_not_retried() -> None:
    class _Dead(_SlicingSocket):
        def recv(self, _size: int) -> bytes:
            raise TimeoutError(errno.ETIMEDOUT, "connection timed out")

    sock = _Dead(5.0)
    with pytest.raises(TimeoutError) as info:
        adb._recv(cast("socket.socket", sock), 1)
    assert info.value.errno == errno.ETIMEDOUT
    assert sock.gettimeout() == 5.0


class _PendingSocket:
    """A socket whose connection never completes."""

    def __init__(self) -> None:
        self.timeout: float | None = None
        self.closed = False

    def settimeout(self, value: float | None) -> None:
        self.timeout = value

    def connect_ex(self, _address: object) -> int:
        # The code a real non-blocking connect reports while it is pending:
        # WSAEWOULDBLOCK on Windows (errno.EINPROGRESS is WSAEINPROGRESS
        # there, which a real connect never returns), EINPROGRESS elsewhere.
        if sys.platform == "win32":
            return getattr(errno, "WSAEWOULDBLOCK", errno.EWOULDBLOCK)
        return errno.EINPROGRESS

    def fileno(self) -> int:
        return 0


def _pending() -> socket.socket:
    return cast("socket.socket", _PendingSocket())


def test_the_pending_socket_reports_a_code_the_product_treats_as_pending() -> None:
    code = _PendingSocket().connect_ex(("127.0.0.1", 1))
    assert code in adb._CONNECT_PENDING


class _SlowSelector:
    """A selector whose wait blocks like a native call, deaf to interrupt_main."""

    def __init__(self, entered: threading.Event | None = None) -> None:
        self.entered = entered
        self.closed = False
        self.registered: list[tuple[object, int]] = []

    def register(self, fileobj: object, events: int) -> None:
        self.registered.append((fileobj, events))

    def select(self, timeout: float | None = None) -> list:
        if self.entered is not None:
            self.entered.set()
        time.sleep(timeout or 0)
        return []

    def close(self) -> None:
        self.closed = True


def _use_slow_selector(
    monkeypatch, entered: threading.Event | None = None
) -> list[_SlowSelector]:
    made: list[_SlowSelector] = []

    def factory() -> _SlowSelector:
        made.append(_SlowSelector(entered))
        return made[-1]

    monkeypatch.setattr(adb.selectors, "DefaultSelector", factory)
    return made


@pytest.mark.usefixtures("python_sigint")
def test_interrupt_arrives_while_the_connect_is_pending(monkeypatch) -> None:
    entered = threading.Event()
    made = _use_slow_selector(monkeypatch, entered)
    interrupter = _Interrupter(entered)
    started = time.perf_counter()
    try:
        with pytest.raises(KeyboardInterrupt):
            adb._connect_sliced(_pending(), ("127.0.0.1", 1), 60)
    finally:
        interrupter.cancel()
    assert entered.is_set()
    assert time.perf_counter() - started < 5
    assert made[0].closed


def test_a_pending_connect_times_out_after_the_logical_timeout(monkeypatch) -> None:
    made = _use_slow_selector(monkeypatch)
    sock = _PendingSocket()
    started = time.perf_counter()
    with pytest.raises(TimeoutError):
        adb._connect_sliced(cast("socket.socket", sock), ("127.0.0.1", 1), 0.1)
    assert 0.05 <= time.perf_counter() - started < 5
    assert sock.timeout == 0.1
    assert made[0].closed
    assert made[0].registered == [(sock, selectors.EVENT_WRITE)]


def _jump_past_deadline(monkeypatch) -> None:
    """Make the clock read 0 when the deadline is set and 100 s on every later read.

    This is a pause of the process right after the connect started, longer
    than any timeout used below.
    """
    reads = iter([0.0])
    monkeypatch.setattr(adb.time, "perf_counter", lambda: next(reads, 100.0))


def test_a_connect_made_during_a_pause_past_the_deadline_succeeds(monkeypatch) -> None:
    with contextlib.ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        allow_port(listener.getsockname()[1])
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Let the real connect complete before the code under test waits.
            sock.settimeout(0.0)
            first = sock.connect_ex(listener.getsockname())
            assert first == 0 or first in adb._CONNECT_PENDING
            peer, _ = listener.accept()
            stack.callback(peer.close)
            _jump_past_deadline(monkeypatch)

            class _Again:
                """The socket again, asked to connect while already connecting."""

                def __init__(self, real: socket.socket) -> None:
                    self.real = real
                    self.timeout: float | None = None

                def settimeout(self, value: float | None) -> None:
                    self.timeout = value

                def connect_ex(self, _address: object) -> int:
                    return next(iter(adb._CONNECT_PENDING))

                def fileno(self) -> int:
                    return self.real.fileno()

                def getsockopt(self, level: int, name: int) -> int:
                    return self.real.getsockopt(level, name)

            again = _Again(sock)
            adb._connect_sliced(
                cast("socket.socket", again), listener.getsockname(), 10
            )
            assert again.timeout == 10
        finally:
            sock.close()


def test_a_connect_still_pending_after_a_pause_times_out(monkeypatch) -> None:
    made = _use_slow_selector(monkeypatch)
    _jump_past_deadline(monkeypatch)
    sock = _PendingSocket()
    with pytest.raises(TimeoutError):
        adb._connect_sliced(cast("socket.socket", sock), ("127.0.0.1", 1), 10)
    assert sock.timeout == 10
    assert made[0].closed
    assert made[0].registered == [(sock, selectors.EVENT_WRITE)]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX descriptor numbers")
def test_connect_wait_works_for_a_descriptor_beyond_select_limit() -> None:
    # select.select raises ValueError for a descriptor >= FD_SETSIZE (1024).
    # One descriptor placed above that limit is enough to show the wait does
    # not use it; 1024 real descriptors are not needed.
    # Loaded by name: type checkers on Windows have no stubs for these.
    fcntl: Any = importlib.import_module("fcntl")
    resource: Any = importlib.import_module("resource")

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = 2048
    raised = False
    if soft != resource.RLIM_INFINITY and soft < wanted:
        if hard != resource.RLIM_INFINITY and hard < wanted:
            pytest.skip(f"hard descriptor limit {hard} is below {wanted}")
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
        raised = True
    left, right = socket.socketpair()
    high = -1
    try:
        try:
            high = fcntl.fcntl(left.fileno(), fcntl.F_DUPFD, 1500)
        except OSError:
            pytest.skip("cannot allocate a descriptor above 1500")

        class _HighSocket(_PendingSocket):
            def fileno(self) -> int:
                return high

            def getsockopt(self, _level: int, _name: int) -> int:
                return 0  # SO_ERROR: connected

        sock = _HighSocket()
        adb._connect_sliced(cast("socket.socket", sock), ("127.0.0.1", 1), 5)
        assert sock.timeout == 5
    finally:
        if high >= 0:
            os.close(high)
        left.close()
        right.close()
        if raised:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_connect_to_a_closed_port_still_fails_as_unavailable() -> None:
    client = AdbClient(
        ServerAddress("127.0.0.1", unused_port()), start_server=False, timeout=2
    )
    with pytest.raises(AdbServerUnavailableError, match="unavailable"):
        client.server_version()


@pytest.mark.skipif(sys.platform != "win32", reason="Winsock error text")
def test_a_refused_connect_has_a_readable_reason_on_windows() -> None:
    # The timeout is long so that a refusal cannot be mistaken for one: a
    # failed connect must be noticed through the exceptional set.
    client = AdbClient(
        ServerAddress("127.0.0.1", unused_port()), start_server=False, timeout=10
    )
    started = time.perf_counter()
    with pytest.raises(AdbServerUnavailableError) as info:
        client.server_version()
    reason = str(info.value.details["reason"])
    assert time.perf_counter() - started < 8
    assert "Unknown error" not in reason
    assert "timed out" not in reason
    assert "10061" in reason or "refused" in reason.lower()


def test_a_transport_id_selects_that_transport(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1", transport_id=4)
    fake_adb.on_shell("d1", "id", b"uid=2000\n")
    fake_adb.on_exec("d1", "cat f", b"x")
    client = client_for(fake_adb)
    assert client.shell("d1", "id", transport_id=4) == b"uid=2000\n"
    assert client.exec_out("d1", "cat f", transport_id=4) == b"x"
    assert fake_adb.requests == [
        "host:transport-id:4",
        "shell:id",
        "host:transport-id:4",
        "exec:cat f",
    ]


def test_a_gone_transport_id_is_device_not_found(fake_adb: FakeAdbServer) -> None:
    fake_adb.add_device("d1", transport_id=5)  # the serial is there, the id is not
    with pytest.raises(DeviceNotFoundError) as info:
        client_for(fake_adb).shell("d1", "id", transport_id=4)
    assert info.value.details["serial"] == "d1"
    assert fake_adb.requests == ["host:transport-id:4"]


@pytest.mark.parametrize("value", [True, "4", 4.0])
def test_a_transport_id_must_be_an_int(fake_adb: FakeAdbServer, value: object) -> None:
    with pytest.raises(TypeError):
        client_for(fake_adb).shell("d1", "id", transport_id=value)  # ty: ignore[invalid-argument-type]
    assert fake_adb.requests == []
