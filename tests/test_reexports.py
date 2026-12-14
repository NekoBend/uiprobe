"""The old module paths of the moved modules still offer every name they had.

Each of the seven modules below was a real module of uiprobe on main at
9ee3361 and is now a thin module that re-exports from `adbwire`; `uiprobe.clipjar`
was a real module on main at decef8e and now re-exports from `adbguest`; and
`uiprobe.device.apps`, `launch` and `vibrate` were real modules on main at
fb133c9 and now re-export from `stateset`. For
each one, `NAMES` is the exact set of its non-dunder module-level names then
(generated from that commit and pasted in), and `ALL` is its `__all__` where it
had one. Every name is the same object as in the new module.

`uiprobe.device.clipboard` was split on main at f7ce013: putting text on the
clipboard and clearing it moved to `stateset.clipboard`, and the paste route
stayed. It keeps every name it had then (`NAMES`, generated the same way) plus
the two it now imports to build on (`ADDED`); the names that moved (`MOVED`),
and every other name that both modules hold, are the same objects in both.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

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
    "uiprobe.device.apps": "stateset.apps",
    "uiprobe.device.launch": "stateset.launch",
    "uiprobe.device.vibrate": "stateset.vibrate",
}

# A name that the old module imported from a module that did not move: it is
# still that object, taken from there (`_SendState` is a send-layer class of
# uiprobe, which stateset must not import).
OTHER_HOMES = {
    "uiprobe.device.apps": {"_SendState": "uiprobe.device.sendstate"},
    "uiprobe.device.vibrate": {"_SendState": "uiprobe.device.sendstate"},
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
    "uiprobe.device.apps": [
        "AdbError",
        "DEFAULT_LAUNCH_TIMEOUT",
        "DeviceNotFoundError",
        "Final",
        "HOME_COMMAND",
        "LAUNCHER_CATEGORY",
        "LAUNCH_POLL_INTERVAL",
        "LaunchFailedError",
        "MAIN_ACTION",
        "MULTIPLE_DISPLAYS_WARNING",
        "PIN_NOT_PROVEN",
        "SCREENSHOT_TIMEOUT",
        "START_MIN_WAIT",
        "UiprobeError",
        "_AppsMixin",
        "_Dispatch",
        "_EXIT_SUFFIX",
        "_FOREGROUND_LIMIT",
        "_SendState",
        "_check_launch_timeout",
        "_dispatch",
        "_escaped",
        "_escaped_line",
        "_input_failure",
        "_png_error",
        "_shown_foreground",
        "_start_failure",
        "_stock_screenshot",
        "annotations",
        "check_package",
        "quote_args",
    ],
    "uiprobe.device.launch": [
        "EXIT_MARKER",
        "Final",
        "MAX_LAUNCH_TIMEOUT",
        "MAX_PACKAGE_LENGTH",
        "NamedTuple",
        "PACKAGE_PATTERN",
        "SYSTEM_PACKAGE",
        "_CLASS_NAME",
        "_CONTROL",
        "_EXIT_VALUE",
        "_FOREGROUND_LIMIT",
        "_MAX_CLASS_NAME",
        "_RESOLVE_INFO",
        "_START_ACTIVITY",
        "_START_DONE",
        "_START_ECHO",
        "_START_INFO",
        "_START_OK",
        "_START_WARNINGS",
        "_StartFailure",
        "_check_launch_timeout",
        "_escaped",
        "_home_package",
        "_is_component",
        "_launcher_component",
        "_lines",
        "_shown_foreground",
        "_spellings",
        "_start_failure",
        "_start_line_kind",
        "_start_report_failure",
        "annotations",
        "re",
    ],
    "uiprobe.device.clipboard": [
        "AdbError",
        "AdbServerUnavailableError",
        "BOUNDS_SHIFT",
        "CLEANUP_CLEAR_TIMEOUT",
        "CLIP_MAY_REMAIN",
        "DEVICE_JAR",
        "DeviceNotFoundError",
        "DeviceOfflineError",
        "DeviceUnauthorizedError",
        "DumpError",
        "EDIT_TEXT",
        "Element",
        "ElementNotFoundError",
        "ExecStream",
        "Final",
        "HELPER_CLEAR_TIMEOUT",
        "HELPER_COMMAND",
        "HELPER_START_TIMEOUT",
        "InputFailedError",
        "JAR_MAY_REMAIN",
        "KEY_AFTER_DUMP",
        "KNOWN_HELPER_ERRORS",
        "MAX_HELPER_NOISE",
        "MultipleDevicesError",
        "NamedTuple",
        "NoReturn",
        "OAT_DIRECTORY",
        "PASTE_KEY",
        "PASTE_WINDOW",
        "PIN_NOT_PROVEN",
        "PasteInterrupted",
        "PasteResult",
        "ROUTE_LIMIT",
        "SEND_STOPPED",
        "STREAM_RESET",
        "SYSTEM_UI_PACKAGES",
        "TYPE_CHECKING",
        "UiprobeError",
        "_CLEAR_BYTE",
        "_CONTENT_FLAGS",
        "_ClipboardMixin",
        "_Dispatch",
        "_EXIT_SUFFIX",
        "_FIXED_MESSAGES",
        "_Field",
        "_HELPER_ERROR",
        "_JOINED_LIMIT",
        "_KEPT_DETAILS",
        "_KEPT_REASONS",
        "_NORMAL_LIMIT",
        "_Outcome",
        "_PasteState",
        "_REFUSALS",
        "_SELECTION_TRIES",
        "_SendState",
        "_WINDOW",
        "_Where",
        "_bounds_after_ok",
        "_chain",
        "_clipboard_text",
        "_could_compose",
        "_details",
        "_fixed_error",
        "_front_package",
        "_helper_ended",
        "_input_failure",
        "_inserted",
        "_is_label",
        "_judge_paste",
        "_key_code",
        "_monotonic",
        "_neighbours",
        "_normal",
        "_normal_forms_explain",
        "_normal_inserted",
        "_outcome_for",
        "_owns",
        "_placeholder_replaced",
        "_raise_detached",
        "_refusal",
        "_replaced",
        "_same_after",
        "_twins",
        "_window_content",
        "_with_origin",
        "annotations",
        "check_package",
        "contextlib",
        "dataclass",
        "fixed_failure",
        "parse_uiautomator_dump",
        "pinned_jar",
        "quote_args",
        "re",
        "require_pinned",
        "shlex",
        "unicodedata",
    ],
    "uiprobe.device.vibrate": [
        "DEFAULT_VIBRATE_MS",
        "EXIT_MARKER",
        "Final",
        "InputFailedError",
        "MAX_VIBRATE_MS",
        "MIN_VIBRATE_API",
        "NamedTuple",
        "VibrateResult",
        "_API_LINE",
        "_API_MARKER",
        "_BACKGROUND_API",
        "_CAPPED_API",
        "_CAPPED_MAX_MS",
        "_DESCRIPTION",
        "_FORM_PATTERNS",
        "_MAX_SHELL_STATUS",
        "_OUTPUT_LIMIT",
        "_OVER_LIMIT_LINE",
        "_REPLY_LIMIT",
        "_SCRIPT_START",
        "_SHELL_PACKAGE",
        "_SHELL_STATUS",
        "_SendState",
        "_UNKNOWN_LINE",
        "_UNSUPPORTED_LINE",
        "_UNSUPPORTED_PATTERN",
        "_VIBRATE_MESSAGES",
        "_VIBRATE_SLACK",
        "_VIBRATOR_MANAGER_API",
        "_VibrateMixin",
        "_check_vibrate_ms",
        "_failure",
        "_reply",
        "_shell_status",
        "_unexpected",
        "_vibrate_command",
        "_vibrate_script",
        "_vibrated",
        "annotations",
        "quote_args",
        "re",
    ],
}

# The module that was split, and where the names that left it went.
SPLIT = {"uiprobe.device.clipboard": "stateset.clipboard"}

# Names the split module did not have, imported now to build the paste route
# on the clipboard part.
ADDED = {"uiprobe.device.clipboard": ["_ClipState", "_ClipboardSetMixin"]}

# Names whose definition moved out of the split module.
MOVED = {
    "uiprobe.device.clipboard": [
        "CLEANUP_CLEAR_TIMEOUT",
        "CLIP_MAY_REMAIN",
        "HELPER_CLEAR_TIMEOUT",
        "HELPER_COMMAND",
        "HELPER_START_TIMEOUT",
        "JAR_MAY_REMAIN",
        "KNOWN_HELPER_ERRORS",
        "MAX_HELPER_NOISE",
        "OAT_DIRECTORY",
        "_CLEAR_BYTE",
        "_HELPER_ERROR",
        "_details",
        "_helper_ended",
    ]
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
    assert public_and_private_names(module) == set(NAMES[old]) | set(ADDED.get(old, []))


@pytest.mark.parametrize("old", sorted(NAMES))
def test_the_old_path_has_the_old_all(old: str) -> None:
    module = importlib.import_module(old)
    if old in ALL:
        assert module.__all__ == ALL[old]
    else:
        assert not hasattr(module, "__all__")


@pytest.mark.parametrize("old", sorted(NEW_PATHS))
def test_every_name_is_the_object_in_the_new_module(old: str) -> None:
    module = importlib.import_module(old)
    new = importlib.import_module(NEW_PATHS[old])
    other = OTHER_HOMES.get(old, {})
    for name in NAMES[old]:
        if name in other:
            home = importlib.import_module(other[name])
            assert getattr(module, name) is getattr(home, name), name
            continue
        assert hasattr(new, name), f"{NEW_PATHS[old]} has no {name}"
        assert getattr(module, name) is getattr(new, name), name


@pytest.mark.parametrize("old", sorted(SPLIT))
def test_the_split_module_shares_its_moved_names_with_the_new_one(old: str) -> None:
    module = importlib.import_module(old)
    new = importlib.import_module(SPLIT[old])
    assert set(MOVED[old]) <= set(NAMES[old])
    shared = set(NAMES[old]) & set(vars(new))
    assert set(MOVED[old]) <= shared
    for name in sorted(shared):
        assert getattr(module, name) is getattr(new, name), name
    for name in MOVED[old]:
        value = getattr(new, name)
        if callable(value) and hasattr(value, "__module__"):
            assert value.__module__ == SPLIT[old], name
    for name in ADDED[old]:
        assert getattr(module, name) is getattr(new, name), name


def test_the_whole_and_the_split_moves_are_told_apart() -> None:
    assert set(NAMES) == set(NEW_PATHS) | set(SPLIT)
    assert not set(NEW_PATHS) & set(SPLIT)


@pytest.mark.parametrize("old", sorted(ALL))
def test_a_star_import_gives_the_old_names(old: str) -> None:
    scope: dict[str, object] = {}
    exec(f"from {old} import *", scope)  # noqa: S102
    assert sorted(set(scope) - {"__builtins__"}) == sorted(ALL[old])


def test_the_moved_modules_are_attributes_of_the_device_package_after_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As on main at fb133c9: after a bare ``import uiprobe`` (nothing else
    # imported yet) every module of `uiprobe.device` is an attribute of it,
    # the three re-exporting ones included. Unload the four packages first;
    # monkeypatch puts the loaded modules back when the test ends.
    mine = {"uiprobe", "stateset", "adbwire", "adbguest"}
    for name in [n for n in sys.modules if n.split(".")[0] in mine]:
        monkeypatch.delitem(sys.modules, name)
    uiprobe = importlib.import_module("uiprobe")
    device = uiprobe.device
    for name in ("apps", "launch", "vibrate"):
        assert getattr(device, name) is sys.modules[f"uiprobe.device.{name}"], name
    folder = Path(device.__file__).parent
    for path in sorted(folder.glob("*.py")):
        if path.name != "__init__.py":
            assert hasattr(device, path.stem), path.stem
