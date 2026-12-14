"""The old module paths of the moved modules still offer every name they had.

Each of the seven modules below was a real module of uiprobe on main at
9ee3361 and is now a thin module that re-exports from `adbwire`; `uiprobe.clipjar`
was a real module on main at decef8e and now re-exports from `adbguest`. For
each one, `NAMES` is the exact set of its non-dunder module-level names then
(generated from that commit and pasted in), and `ALL` is its `__all__` where it
had one. Every name is the same object as in the new module.
"""

from __future__ import annotations

import importlib

import pytest

NEW_PATHS = {
    "uiprobe._json": "adbwire._json",
    "uiprobe.adb": "adbwire.adb",
    "uiprobe.packagename": "adbwire.packagename",
    "uiprobe.device.select": "adbwire.select",
    "uiprobe.device.state": "adbwire.state",
    "uiprobe.device.pin": "adbwire.pin",
    "uiprobe.device.failure": "adbwire.failure",
    "uiprobe.clipjar": "adbguest.clipjar",
}

NAMES = {
    "uiprobe._json": [
        "Final",
        "_JOINERS",
        "_NON_ASCII",
        "_UNSAFE_CATEGORIES",
        "_escape",
        "annotations",
        "dumps",
        "json",
        "re",
        "unicodedata",
    ],
    "uiprobe.adb": [
        "AdbClient",
        "AdbError",
        "AdbServerUnavailableError",
        "DEFAULT_PORT",
        "DEFAULT_SERVER",
        "DeviceInfo",
        "DeviceNotFoundError",
        "DeviceOfflineError",
        "DeviceUnauthorizedError",
        "ExecStream",
        "Final",
        "MAX_INT_DIGITS",
        "MAX_OUTPUT_BYTES",
        "MAX_REMOTE_PATH",
        "MAX_STREAM_LINE",
        "Path",
        "START_RETRY_INTERVAL",
        "START_RETRY_SECONDS",
        "START_SERVER_TIMEOUT",
        "STREAM_RESET",
        "SYNC_CHUNK",
        "ServerAddress",
        "TYPE_CHECKING",
        "UiprobeError",
        "WAIT_SLICE",
        "_ADB_ADDRESS_VARIABLE",
        "_ADDRESS_FORMAT",
        "_ADDRESS_VARIABLES",
        "_CONNECT_PENDING",
        "_FIELD_TOKEN",
        "_HEX4",
        "_NO_SERIAL",
        "_START_HINTS",
        "_ZONE_MAX_LENGTH",
        "_ZONE_PATTERN",
        "_connect_sliced",
        "_existing_file",
        "_fail",
        "_literal_host",
        "_new_socket",
        "_os_error",
        "_parse_device_line",
        "_parse_hex4",
        "_parse_port",
        "_parse_tcp_address",
        "_read_exact",
        "_read_length_prefixed",
        "_read_to_eof",
        "_recv",
        "_request_details",
        "_scope_index",
        "_search_path",
        "_send_request",
        "_split_serial",
        "_start_server_environment",
        "_timeout_error",
        "_transport_error",
        "annotations",
        "ascii_int",
        "contextlib",
        "dataclass",
        "errno",
        "find_adb",
        "ipaddress",
        "os",
        "parse_devices_l",
        "quote_args",
        "re",
        "resolve_server_address",
        "selectors",
        "shlex",
        "socket",
        "start_blocked_by_environment",
        "subprocess",
        "sys",
        "time",
    ],
    "uiprobe.packagename": [
        "Final",
        "MAX_PACKAGE_LENGTH",
        "PACKAGE_PATTERN",
        "annotations",
        "check_package",
        "re",
    ],
    "uiprobe.device.select": [
        "AdbClient",
        "AdbError",
        "AdbServerUnavailableError",
        "DeviceDetails",
        "DeviceIdentity",
        "DeviceInfo",
        "DeviceNotFoundError",
        "DeviceOfflineError",
        "DeviceUnauthorizedError",
        "Final",
        "IDENTITY_COMMAND",
        "MultipleDevicesError",
        "NamedTuple",
        "OFFLINE_STATE",
        "PIN_NOT_PROVEN",
        "READY_STATE",
        "TYPE_CHECKING",
        "UiprobeError",
        "_BOOT_ID",
        "_Dispatch",
        "_OPTIONAL_ERRORS",
        "_brief",
        "_check_serial",
        "_dispatch",
        "_getprop",
        "_make_client",
        "_parse_identity",
        "_select_requested",
        "_state_error",
        "annotations",
        "ascii_int",
        "dataclass",
        "device_details",
        "devices",
        "find_adb",
        "os",
        "quote_args",
        "re",
        "resolve_server_address",
        "select_device",
        "start_blocked_by_environment",
    ],
    "uiprobe.device.state": [
        "DeviceIdentity",
        "TYPE_CHECKING",
        "_DeviceState",
        "_Dispatch",
        "_check_serial",
        "_make_client",
        "annotations",
        "os",
        "select_device",
        "time",
    ],
    "uiprobe.device.pin": [
        "AdbError",
        "AdbServerUnavailableError",
        "Callable",
        "DeviceIdentity",
        "DeviceNotFoundError",
        "DeviceUnauthorizedError",
        "Final",
        "IDENTITY_COMMAND",
        "MAX_RECONNECTS",
        "MAX_REPINS",
        "OFFLINE_STATE",
        "PIN_NOT_PROVEN",
        "PIN_WAIT_STOPPED",
        "READY_STATE",
        "REPIN_POLL",
        "REPIN_WAIT",
        "SEND_STOPPED",
        "TYPE_CHECKING",
        "UiprobeError",
        "_CHANGING_COMMANDS",
        "_DeviceState",
        "_Dispatch",
        "_OPTIONAL_ERRORS",
        "_PinMixin",
        "_SCRIPT_START",
        "_monotonic",
        "_parse_identity",
        "annotations",
        "time",
    ],
    "uiprobe.device.failure": [
        "EXIT_MARKER",
        "Final",
        "InputFailedError",
        "TYPE_CHECKING",
        "_EXIT_SUFFIX",
        "_EXIT_VALUE",
        "_MAX_STATUS",
        "_OUTPUT_LIMIT",
        "_escaped",
        "_escaped_line",
        "_input_failure",
        "_lines",
        "annotations",
        "re",
    ],
    "uiprobe.clipjar": [
        "Insn",
        "Operand",
        "ACC_PRIVATE",
        "ACC_PUBLIC",
        "ACC_STATIC",
        "AVAILABLE",
        "BAOS",
        "BAOS_INIT",
        "BAOS_TO_STRING",
        "BAOS_WRITE",
        "CLASS_NAME",
        "CLIPDATA",
        "CLS",
        "CONCAT",
        "DEVICE_JAR",
        "EQUALS",
        "EXIT",
        "FILE",
        "FILE_DELETE",
        "FILE_INIT",
        "FLUSH",
        "FOR_NAME",
        "Field",
        "Final",
        "GET_CAUSE",
        "GET_CLASS",
        "GET_METHOD",
        "GET_METHODS",
        "INTEGER_TYPE",
        "INVOKE",
        "IS",
        "JAR_SHA256",
        "MAIN",
        "MAIN_CODE",
        "METHODS",
        "METHOD_NAME",
        "M_REFL",
        "Meth",
        "MethodDef",
        "NEW_PLAIN_TEXT",
        "NO_INDEX",
        "NSME",
        "NSME_INIT",
        "OBJ",
        "OPS",
        "PARAM_TYPES",
        "PRINTLN",
        "PS",
        "Pools",
        "READ",
        "SELF",
        "SET",
        "SET_CODE",
        "SLEEP",
        "STR",
        "SYSTEM_IN",
        "SYSTEM_OUT",
        "Str",
        "Type",
        "VALUE_OF",
        "WIDTH",
        "adler32",
        "annotations",
        "assemble",
        "build_dex",
        "build_jar",
        "code_item",
        "crc32",
        "dataclass",
        "encode",
        "hashlib",
        "label_addresses",
        "le",
        "mutf8",
        "pinned_jar",
        "put",
        "require_pinned",
        "shorty",
        "split_descriptors",
        "uleb",
        "words",
    ],
}

# `__all__` of the original, for the modules that had one.
ALL = {
    "uiprobe._json": [
        "dumps",
    ],
    "uiprobe.adb": [
        "DEFAULT_SERVER",
        "AdbClient",
        "DeviceInfo",
        "ExecStream",
        "ServerAddress",
        "find_adb",
        "parse_devices_l",
        "quote_args",
        "resolve_server_address",
    ],
    "uiprobe.packagename": [
        "MAX_PACKAGE_LENGTH",
        "PACKAGE_PATTERN",
        "check_package",
    ],
}


def public_and_private_names(module: object) -> set[str]:
    return {
        name
        for name in vars(module)
        if not (name.startswith("__") and name.endswith("__"))
    }


@pytest.mark.parametrize("old", sorted(NAMES))
def test_the_old_path_offers_exactly_the_old_names(old: str) -> None:
    module = importlib.import_module(old)
    assert public_and_private_names(module) == set(NAMES[old])


@pytest.mark.parametrize("old", sorted(NAMES))
def test_the_old_path_has_the_old_all(old: str) -> None:
    module = importlib.import_module(old)
    if old in ALL:
        assert module.__all__ == ALL[old]
    else:
        assert not hasattr(module, "__all__")


@pytest.mark.parametrize("old", sorted(NAMES))
def test_every_name_is_the_object_in_the_new_module(old: str) -> None:
    module = importlib.import_module(old)
    new = importlib.import_module(NEW_PATHS[old])
    for name in NAMES[old]:
        assert hasattr(new, name), f"{NEW_PATHS[old]} has no {name}"
        assert getattr(module, name) is getattr(new, name), name


@pytest.mark.parametrize("old", sorted(ALL))
def test_a_star_import_gives_the_old_names(old: str) -> None:
    scope: dict[str, object] = {}
    exec(f"from {old} import *", scope)  # noqa: S102
    assert sorted(set(scope) - {"__builtins__"}) == sorted(ALL[old])
