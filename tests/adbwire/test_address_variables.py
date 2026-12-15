"""How the adb server address and the adb executable are chosen from the
environment: ``ANDROID_ADB_SERVER_ADDRESS`` read as adb reads it, the port
digits of every source, and the shared variable ``ADBWIRE_ADB``.

Every value and result is written out here; the rules are those of the
logprobe reader: the host only, an IPv4 address, an IPv6 address in square
brackets or ``localhost``, and ports of 1 to 5 ASCII digits.
"""

from __future__ import annotations

import copy
import pickle
import socket
import stat
import sys
from typing import TYPE_CHECKING

import pytest

from adbwire.adb import (
    ADB_VARIABLE,
    DEFAULT_SERVER,
    ServerAddress,
    adb_variables,
    find_adb,
    resolve_server_address,
)
from adbwire.errors import AdbVariableError, AdbwireError

if TYPE_CHECKING:
    from pathlib import Path

VARIABLE = "ANDROID_ADB_SERVER_ADDRESS"
ADB_NAME = "adb.exe" if sys.platform == "win32" else "adb"


def _no_lookup(*args: object, **_kwargs: object) -> None:
    msg = f"name resolution attempted: {args!r}"
    raise AssertionError(msg)


def _fake_if_nametoindex(name: str) -> int:
    if name == "eth0":
        return 7
    raise OSError("no such device")


@pytest.fixture(autouse=True)
def _no_name_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    """No host name is ever looked up; the only interface is eth0."""
    monkeypatch.setattr(socket, "getaddrinfo", _no_lookup)
    monkeypatch.setattr(socket, "gethostbyname", _no_lookup)
    monkeypatch.setattr(socket, "gethostbyname_ex", _no_lookup)
    monkeypatch.setattr(socket, "if_nametoindex", _fake_if_nametoindex)


# --- ANDROID_ADB_SERVER_ADDRESS: accepted values ---


@pytest.mark.parametrize(
    ("value", "port", "host", "expected_port"),
    [
        ("192.0.2.1", None, "192.0.2.1", 5037),
        ("192.0.2.1", "5038", "192.0.2.1", 5038),
        ("localhost", None, "127.0.0.1", 5037),
        ("LOCALHOST", None, "127.0.0.1", 5037),
        ("LocalHost", "5039", "127.0.0.1", 5039),
        ("[::1]", None, "::1", 5037),
        ("[::1]", "5038", "::1", 5038),
        ("[fe80::1%12]", None, "fe80::1%12", 5037),
        ("[fe80::1%eth0]", None, "fe80::1%eth0", 5037),
    ],
)
def test_the_variable_is_read_as_a_host(
    value: str, port: str | None, host: str, expected_port: int
) -> None:
    env = {VARIABLE: value}
    if port is not None:
        env["ANDROID_ADB_SERVER_PORT"] = port
    address = resolve_server_address(None, env)
    assert address == ServerAddress(host, expected_port)
    # A chosen address: adb is never started for it.
    assert address.is_default is False


# --- ANDROID_ADB_SERVER_ADDRESS: refused values ---


@pytest.mark.parametrize(
    "value",
    [
        "::1",  # IPv6 without brackets
        "fe80::1%12",
        "2001:db8::1",
        "[192.0.2.1]",  # brackets are for IPv6 only
        "[localhost]",
        "[::1]:5038",  # a port
        "192.0.2.1:5038",
        "localhost:5037",
        "[::1",  # one bracket only
        "::1]",
        "[]",
        "[",
        "]",
        "adb.example",  # host names are never resolved
        "my-host",
        " 192.0.2.1",
        "[fe80::1%a!b]",  # a zone that is not well formed
        "[fe80::1%" + "a" * 64 + "]",  # a zone of 64 characters
        "[fe80::1%wlan9]",  # an interface this machine does not have
        "tcp:192.0.2.1:5037",
    ],
)
def test_a_value_that_is_not_a_host_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_ADDRESS") as info:
        resolve_server_address(None, {VARIABLE: value})
    message = str(info.value)
    assert message == (
        "ANDROID_ADB_SERVER_ADDRESS must be an IP address (IPv4, or IPv6 in square"
        " brackets such as [::1]) or 'localhost'; host names are not resolved, so"
        " write the server's IP address there, or set"
        f" ADB_SERVER_SOCKET=tcp:IP:PORT; got {value!r}"
    )
    assert "[::1]" in message


def test_a_zone_of_63_characters_is_still_checked_as_a_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zone = "a" * 63
    monkeypatch.setattr(socket, "if_nametoindex", lambda name: 9 if name == zone else 0)
    address = resolve_server_address(None, {VARIABLE: f"[fe80::1%{zone}]"})
    assert address.host == f"fe80::1%{zone}"


def test_an_empty_variable_counts_as_unset() -> None:
    assert resolve_server_address(None, {VARIABLE: ""}) == DEFAULT_SERVER
    assert resolve_server_address(None, {VARIABLE: ""}).is_default is True
    env = {VARIABLE: "", "ANDROID_ADB_SERVER_PORT": "5038"}
    assert resolve_server_address(None, env) == ServerAddress("127.0.0.1", 5038)


# --- the order of the sources ---


def test_the_argument_comes_before_every_variable() -> None:
    env = {
        "ADB_SERVER_SOCKET": "tcp:192.0.2.2:5040",
        VARIABLE: "adb.example",
        "ANDROID_ADB_SERVER_PORT": "005037",
    }
    address = resolve_server_address("tcp:192.0.2.3:5041", env)
    assert address == ServerAddress("192.0.2.3", 5041)


def test_adb_server_socket_comes_before_the_variable() -> None:
    env = {"ADB_SERVER_SOCKET": "tcp:192.0.2.2:5040", VARIABLE: "192.0.2.1"}
    assert resolve_server_address(None, env) == ServerAddress("192.0.2.2", 5040)


@pytest.mark.parametrize(
    ("host", "port"),
    [("adb.example", "005037"), ("::1", "x"), ("192.0.2.1", "70000")],
)
def test_with_adb_server_socket_the_other_two_are_not_read(
    host: str, port: str
) -> None:
    env = {
        "ADB_SERVER_SOCKET": "tcp:192.0.2.2:5040",
        VARIABLE: host,
        "ANDROID_ADB_SERVER_PORT": port,
    }
    assert resolve_server_address(None, env) == ServerAddress("192.0.2.2", 5040)


def test_the_port_variable_is_checked_before_the_address_variable() -> None:
    env = {VARIABLE: "adb.example", "ANDROID_ADB_SERVER_PORT": "005037"}
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_PORT") as info:
        resolve_server_address(None, env)
    assert VARIABLE not in str(info.value)


def test_the_port_variable_alone_is_a_port_on_the_loopback() -> None:
    env = {"ANDROID_ADB_SERVER_PORT": "5038"}
    assert resolve_server_address(None, env) == ServerAddress("127.0.0.1", 5038)


# --- the port digits, for every source ---


@pytest.mark.parametrize(
    ("text", "port"), [("1", 1), ("5037", 5037), ("05037", 5037), ("65535", 65535)]
)
def test_ports_of_one_to_five_digits_are_accepted(text: str, port: int) -> None:
    env_port = {"ANDROID_ADB_SERVER_PORT": text}
    assert resolve_server_address(None, env_port).port == port
    env_both = {VARIABLE: "192.0.2.1", "ANDROID_ADB_SERVER_PORT": text}
    assert resolve_server_address(None, env_both).port == port
    socket_value = {"ADB_SERVER_SOCKET": f"tcp:127.0.0.1:{text}"}
    assert resolve_server_address(None, socket_value).port == port
    assert resolve_server_address(f"tcp:127.0.0.1:{text}", {}).port == port
    assert resolve_server_address(f"tcp:[::1]:{text}", {}).port == port


@pytest.mark.parametrize(
    "text", ["005037", "0005037", "000000001", "0", "00000", "65536", "99999", "-1"]
)
def test_other_ports_are_refused_from_every_source(text: str) -> None:
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_PORT"):
        resolve_server_address(None, {"ANDROID_ADB_SERVER_PORT": text})
    with pytest.raises(ValueError, match="ANDROID_ADB_SERVER_PORT"):
        resolve_server_address(
            None, {VARIABLE: "192.0.2.1", "ANDROID_ADB_SERVER_PORT": text}
        )
    with pytest.raises(ValueError, match="ADB_SERVER_SOCKET"):
        resolve_server_address(None, {"ADB_SERVER_SOCKET": f"tcp:127.0.0.1:{text}"})
    with pytest.raises(ValueError, match="adb server argument"):
        resolve_server_address(f"tcp:127.0.0.1:{text}", {})


def test_the_messages_of_the_other_sources_are_unchanged() -> None:
    with pytest.raises(ValueError, match="invalid port") as info:
        resolve_server_address("tcp:127.0.0.1:005037", {})
    assert str(info.value) == (
        "adb server argument: invalid port '005037' (expected 1-65535)"
    )
    with pytest.raises(ValueError, match="invalid port") as info:
        resolve_server_address(None, {"ANDROID_ADB_SERVER_PORT": "005037"})
    assert str(info.value) == (
        "ANDROID_ADB_SERVER_PORT: invalid port '005037' (expected 1-65535)"
    )


# --- ADBWIRE_ADB and the tool's own variable ---


def make_file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_the_variable_names() -> None:
    assert ADB_VARIABLE == "ADBWIRE_ADB"
    assert adb_variables() == ("ADBWIRE_ADB",)
    assert adb_variables("UIPROBE_ADB") == ("UIPROBE_ADB", "ADBWIRE_ADB")


def test_the_tool_variable_comes_before_adbwire_adb(tmp_path: Path) -> None:
    tool = make_file(tmp_path / "tool" / ADB_NAME)
    shared = make_file(tmp_path / "shared" / ADB_NAME)
    env = {"UIPROBE_ADB": str(tool), "ADBWIRE_ADB": str(shared)}
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == tool


def test_adbwire_adb_comes_before_path_and_the_sdk(tmp_path: Path) -> None:
    shared = make_file(tmp_path / "shared" / ADB_NAME)
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    sdk = make_file(tmp_path / "sdk" / "platform-tools" / ADB_NAME)
    env = {
        "ADBWIRE_ADB": str(shared),
        "PATH": str(on_path.parent),
        "ANDROID_HOME": str(tmp_path / "sdk"),
    }
    assert find_adb(None, env) == shared
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == shared
    del env["ADBWIRE_ADB"]
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == on_path
    del env["PATH"]
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == sdk


def test_the_argument_comes_before_both_variables(tmp_path: Path) -> None:
    arg = make_file(tmp_path / "arg" / ADB_NAME)
    env = {
        "UIPROBE_ADB": str(tmp_path / "missing"),
        "ADBWIRE_ADB": str(tmp_path / "missing"),
    }
    assert find_adb(arg, env, tool_variable="UIPROBE_ADB") == arg


def test_a_wrong_adbwire_adb_is_an_error_that_names_it(tmp_path: Path) -> None:
    env = {"ADBWIRE_ADB": str(tmp_path / "missing")}
    with pytest.raises(ValueError, match=r"^ADBWIRE_ADB: not an existing file: "):
        find_adb(None, env)
    with pytest.raises(ValueError, match=r"^ADBWIRE_ADB: not an existing file: "):
        find_adb(None, env, tool_variable="UIPROBE_ADB")


def test_a_wrong_tool_variable_is_an_error_even_with_a_right_adbwire_adb(
    tmp_path: Path,
) -> None:
    shared = make_file(tmp_path / "shared" / ADB_NAME)
    env = {"UIPROBE_ADB": str(tmp_path / "missing"), "ADBWIRE_ADB": str(shared)}
    with pytest.raises(ValueError, match=r"^UIPROBE_ADB: not an existing file: "):
        find_adb(None, env, tool_variable="UIPROBE_ADB")


def test_empty_variables_count_as_unset(tmp_path: Path) -> None:
    on_path = make_file(tmp_path / "bin" / ADB_NAME)
    env = {"UIPROBE_ADB": "", "ADBWIRE_ADB": "", "PATH": str(on_path.parent)}
    assert find_adb(None, env, tool_variable="UIPROBE_ADB") == on_path
    assert find_adb(None, {"UIPROBE_ADB": "", "ADBWIRE_ADB": ""}) is None


def test_a_caller_without_a_tool_variable_reads_adbwire_adb_only(
    tmp_path: Path,
) -> None:
    # The form of a tool that names no variable of its own: UIPROBE_ADB is not
    # read at all, not even when it is wrong.
    shared = make_file(tmp_path / "shared" / ADB_NAME)
    tool = make_file(tmp_path / "tool" / ADB_NAME)
    assert find_adb(None, {"UIPROBE_ADB": str(tool)}) is None
    env = {"UIPROBE_ADB": str(tmp_path / "missing"), "ADBWIRE_ADB": str(shared)}
    assert find_adb(None, env) == shared


# --- the error of a wrong variable carries its name ---


@pytest.mark.parametrize(
    ("env", "variable", "message"),
    [
        (
            {"ADB_SERVER_SOCKET": "nonsense"},
            "ADB_SERVER_SOCKET",
            "ADB_SERVER_SOCKET: invalid address 'nonsense' (expected tcp:HOST:PORT)",
        ),
        (
            {"ADB_SERVER_SOCKET": "tcp:127.0.0.1:0"},
            "ADB_SERVER_SOCKET",
            "ADB_SERVER_SOCKET: invalid port '0' (expected 1-65535)",
        ),
        (
            {"ANDROID_ADB_SERVER_PORT": "x", VARIABLE: "adb.example"},
            "ANDROID_ADB_SERVER_PORT",
            "ANDROID_ADB_SERVER_PORT: invalid port 'x' (expected 1-65535)",
        ),
        (
            {"ANDROID_ADB_SERVER_PORT": "5038", VARIABLE: "adb.example"},
            VARIABLE,
            "ANDROID_ADB_SERVER_ADDRESS must be an IP address (IPv4, or IPv6 in"
            " square brackets such as [::1]) or 'localhost'; host names are not"
            " resolved, so write the server's IP address there, or set"
            " ADB_SERVER_SOCKET=tcp:IP:PORT; got 'adb.example'",
        ),
    ],
)
def test_the_error_of_an_address_variable_carries_its_name(
    env: dict[str, str], variable: str, message: str
) -> None:
    with pytest.raises(ValueError, match=variable) as info:
        resolve_server_address(None, env)
    assert type(info.value) is AdbVariableError
    assert info.value.variable == variable
    assert str(info.value) == message


@pytest.mark.parametrize("variable", ["UIPROBE_ADB", "ADBWIRE_ADB"])
def test_the_error_of_an_adb_variable_carries_its_name(
    tmp_path: Path, variable: str
) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(AdbVariableError) as info:
        find_adb(None, {variable: str(missing)}, tool_variable="UIPROBE_ADB")
    assert info.value.variable == variable
    assert str(info.value) == f"{variable}: not an existing file: {missing}"


def test_the_error_of_an_argument_names_no_variable(tmp_path: Path) -> None:
    env = {"ADB_SERVER_SOCKET": "nonsense", "ADBWIRE_ADB": "nonsense"}
    with pytest.raises(ValueError, match="adb server argument") as info:
        resolve_server_address("nonsense", env)
    assert type(info.value) is ValueError
    with pytest.raises(ValueError, match="adb argument") as info:
        find_adb(tmp_path / "missing", env)
    assert type(info.value) is ValueError


def test_the_variable_error_is_a_value_error_that_can_be_copied() -> None:
    error = AdbVariableError("X: bad", "X")
    # A wrong setting, not a problem with a device or adb.
    assert not isinstance(error, AdbwireError)
    for other in (copy.copy(error), pickle.loads(pickle.dumps(error))):  # noqa: S301
        assert type(other) is AdbVariableError
        assert (str(other), other.variable) == ("X: bad", "X")
