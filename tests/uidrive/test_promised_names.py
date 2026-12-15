"""The uidrive names that code built on uidrive uses.

The programs import these names from uidrive, or reach them through a
uidrive module (their tests patch some of them). They are listed so that a
change to any of them is seen as a change of what uidrive promises. SOURCE
holds the names the programs' own code uses; TESTS holds the names only their
tests use. Methods that are called on an object, such as `Device.tap`, are
listed with their class. This file checks only that each listed name exists.
A name may be listed before anything uses it.
"""

from __future__ import annotations

import importlib

import pytest

# Used by the source of the other programs.
SOURCE = (
    "uidrive.configpath._check_config_path",
    "uidrive.configpath._hint_path",
    "uidrive.configpath._is_missing",
    "uidrive.device.Device",
    "uidrive.device.Device._wheel_scroll",
    "uidrive.device.Device._wheel_supported",
    "uidrive.device.Device.key",
    "uidrive.device.Device.tap",
    "uidrive.keyrules.KEYS_TABLE_KEYS",
    "uidrive.keyrules.REFUSE_KEYS",
    "uidrive.keyrules.REFUSE_PREFIXES",
    "uidrive.keyrules.key_identity",
    "uidrive.keyrules.removal_warnings",
    "uidrive.keyrules.with_fixed_keys",
    "uidrive.keys.FIXED_DEVICE_KEYS",
    "uidrive.settingsfile.DEFAULTS_VERSION",
    "uidrive.settingsfile.FORMAT_VERSION",
    "uidrive.settingsfile.MAX_SETTINGS_BYTES",
    "uidrive.settingsfile.SETTINGS_FILE",
    "uidrive.settingsfile.SettingsError",
    "uidrive.settingsfile._Reader",
    "uidrive.settingsfile._Reader.boolean",
    "uidrive.settingsfile._Reader.fail",
    "uidrive.settingsfile._Reader.integer",
    "uidrive.settingsfile._Reader.strings",
    "uidrive.settingsfile._Reader.table",
    "uidrive.settingsfile._capped",
    "uidrive.settingsfile._folder_form_base",
    "uidrive.settingsfile._read_bytes",
    "uidrive.settingsfile._shown",
    "uidrive.settingsfile._value_text",
    "uidrive.settingsfile._without_trailing_separators",
    "uidrive.settingsfile.merge_versioned",
    "uidrive.settingsfile.read_toml",
)
# Used only by the programs' tests: values they patch, the modules they reach
# into, and the paths their table of moved names looks up
# (tests/test_old_names.py).
TESTS = (
    "uidrive",
    "uidrive.AdbError",
    "uidrive.AdbServerUnavailableError",
    "uidrive.CLIPBOARD_TEXT_LIMIT",
    "uidrive.DEVICE_WIDE_KEYS",
    "uidrive.DEVICE_WIDE_KEY_PREFIXES",
    "uidrive.Device",
    "uidrive.Device.key",
    "uidrive.Device.paste_text",
    "uidrive.Device.scroll",
    "uidrive.Device.scroll_display",
    "uidrive.Device.swipe",
    "uidrive.Device.tap",
    "uidrive.Device.type_text",
    "uidrive.DeviceNotFoundError",
    "uidrive.DeviceOfflineError",
    "uidrive.DeviceUnauthorizedError",
    "uidrive.DisplaySizeUnknownError",
    "uidrive.DumpError",
    "uidrive.ElementNotFoundError",
    "uidrive.ElementNotVisibleError",
    "uidrive.FIXED_DEVICE_KEYS",
    "uidrive.InputFailedError",
    "uidrive.KEY_ALIASES",
    "uidrive.LaunchFailedError",
    "uidrive.MultipleDevicesError",
    "uidrive.MultipleElementsError",
    "uidrive.PASTE_WINDOW",
    "uidrive.PasteInterrupted",
    "uidrive.PasteResult",
    "uidrive.ROUTE_LIMIT",
    "uidrive.RefusedKeys",
    "uidrive.SYSTEM_UI_PACKAGES",
    "uidrive.ScreenshotFailedError",
    "uidrive.TYPE_PIECE_SIZE",
    "uidrive.TextNotTypedError",
    "uidrive.UiprobeError",
    "uidrive.__all__",
    "uidrive.__file__",
    "uidrive.__name__",
    "uidrive.__version__",
    "uidrive.cli",
    "uidrive.cli._HANDLERS",
    "uidrive.cli.__all__",
    "uidrive.cli.__name__",
    "uidrive.cli._program",
    "uidrive.cli.commands",
    "uidrive.cli.commands._stdin_text",
    "uidrive.cli.main",
    "uidrive.cli.parser",
    "uidrive.cli.run",
    "uidrive.clipboard",
    "uidrive.clipboard.AdbError",
    "uidrive.clipboard.AdbServerUnavailableError",
    "uidrive.clipboard.BOUNDS_SHIFT",
    "uidrive.clipboard.CLEANUP_CLEAR_TIMEOUT",
    "uidrive.clipboard.CLIP_MAY_REMAIN",
    "uidrive.clipboard.DEVICE_JAR",
    "uidrive.clipboard.DeviceNotFoundError",
    "uidrive.clipboard.DeviceOfflineError",
    "uidrive.clipboard.DeviceUnauthorizedError",
    "uidrive.clipboard.DumpError",
    "uidrive.clipboard.EDIT_TEXT",
    "uidrive.clipboard.Element",
    "uidrive.clipboard.ElementNotFoundError",
    "uidrive.clipboard.ExecStream",
    "uidrive.clipboard.HELPER_CLEAR_TIMEOUT",
    "uidrive.clipboard.HELPER_COMMAND",
    "uidrive.clipboard.HELPER_START_TIMEOUT",
    "uidrive.clipboard.InputFailedError",
    "uidrive.clipboard.JAR_MAY_REMAIN",
    "uidrive.clipboard.KEY_AFTER_DUMP",
    "uidrive.clipboard.KNOWN_HELPER_ERRORS",
    "uidrive.clipboard.MAX_HELPER_NOISE",
    "uidrive.clipboard.MultipleDevicesError",
    "uidrive.clipboard.OAT_DIRECTORY",
    "uidrive.clipboard.PASTE_KEY",
    "uidrive.clipboard.PASTE_WINDOW",
    "uidrive.clipboard.PIN_NOT_PROVEN",
    "uidrive.clipboard.PasteInterrupted",
    "uidrive.clipboard.PasteResult",
    "uidrive.clipboard.ROUTE_LIMIT",
    "uidrive.clipboard.SEND_STOPPED",
    "uidrive.clipboard.STREAM_RESET",
    "uidrive.clipboard.SYSTEM_UI_PACKAGES",
    "uidrive.clipboard.UiprobeError",
    "uidrive.clipboard._ClipboardMixin",
    "uidrive.clipboard._ClipboardMixin._helper_jar",
    "uidrive.clipboard._Field",
    "uidrive.clipboard._Where",
    "uidrive.clipboard._bounds_after_ok",
    "uidrive.clipboard._chain",
    "uidrive.clipboard._could_compose",
    "uidrive.clipboard._inserted",
    "uidrive.clipboard._judge_paste",
    "uidrive.clipboard._neighbours",
    "uidrive.clipboard._placeholder_replaced",
    "uidrive.clipboard._same_after",
    "uidrive.clipboard._window_content",
    "uidrive.clipboard.check_package",
    "uidrive.clipboard.fixed_failure",
    "uidrive.clipboard.parse_uiautomator_dump",
    "uidrive.clipboard.pinned_jar",
    "uidrive.clipboard.quote_args",
    "uidrive.clipboard.require_pinned",
    "uidrive.configpath",
    "uidrive.configpath._ON_WINDOWS",
    "uidrive.device",
    "uidrive.gestures",
    "uidrive.gestures.Bounds",
    "uidrive.gestures.DEFAULT_PRESS_MS",
    "uidrive.gestures.DEFAULT_SWIPE_MS",
    "uidrive.gestures.DisplaySizeUnknownError",
    "uidrive.gestures.Element",
    "uidrive.gestures.LONG_PRESS_MS",
    "uidrive.gestures.MAX_PRESS_MS",
    "uidrive.gestures.MAX_WHEEL_AMOUNT",
    "uidrive.gestures.SCROLL_EDGE_PERCENT",
    "uidrive.gestures.SCROLL_INSET_PERCENT",
    "uidrive.gestures.Screen",
    "uidrive.input",
    "uidrive.input.AdbError",
    "uidrive.input.Bounds",
    "uidrive.input.DEFAULT_PRESS_MS",
    "uidrive.input.DEFAULT_SWIPE_MS",
    "uidrive.input.DisplaySizeUnknownError",
    "uidrive.input.Element",
    "uidrive.input.InputFailedError",
    "uidrive.input.LONG_PRESS_MS",
    "uidrive.input.MAX_WHEEL_AMOUNT",
    "uidrive.input.PIN_NOT_PROVEN",
    "uidrive.input.RefusedKeys",
    "uidrive.input.UiprobeError",
    "uidrive.input._InputMixin",
    "uidrive.input.quote_args",
    "uidrive.keyrules",
    "uidrive.keyrules.DEVICE_WIDE_KEYS",
    "uidrive.keyrules.DEVICE_WIDE_KEY_PREFIXES",
    "uidrive.keyrules.FIXED_DEVICE_KEYS",
    "uidrive.keyrules.LATER_KEYS",
    "uidrive.keyrules.LATER_PREFIXES",
    "uidrive.keyrules.read_key_rules",
    "uidrive.keys",
    "uidrive.keys.DEVICE_WIDE_KEYS",
    "uidrive.keys.DEVICE_WIDE_KEY_PREFIXES",
    "uidrive.keys.KEY_ALIASES",
    "uidrive.keys.RefusedKeys",
    "uidrive.sendstate",
    "uidrive.sendstate._SendState",
    "uidrive.settingsfile",
    "uidrive.settingsfile._READ_FLAGS",
    "uidrive.text",
    "uidrive.text.AdbServerUnavailableError",
    "uidrive.text.CLIPBOARD_TEXT_LIMIT",
    "uidrive.text.DeviceNotFoundError",
    "uidrive.text.DeviceOfflineError",
    "uidrive.text.DeviceUnauthorizedError",
    "uidrive.text.InputFailedError",
    "uidrive.text.PIN_NOT_PROVEN",
    "uidrive.text.TYPE_PIECE_SIZE",
    "uidrive.text.TextNotTypedError",
    "uidrive.text.UiprobeError",
)
PROMISED = frozenset({*SOURCE, *TESTS})


def _resolve(name: str) -> object:
    """The object `name` stands for: the longest importable module, then
    attributes."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        try:
            value: object = importlib.import_module(".".join(parts[:end]))
        except ModuleNotFoundError:
            continue
        for attribute in parts[end:]:
            value = getattr(value, attribute)
        return value
    msg = f"no module for {name}"
    raise ModuleNotFoundError(msg)


@pytest.mark.parametrize("name", sorted(PROMISED))
def test_each_promised_name_exists(name: str) -> None:
    assert name.split(".")[0] == "uidrive"
    _resolve(name)


def test_the_lists_are_sorted_and_apart() -> None:
    assert list(SOURCE) == sorted(set(SOURCE))
    assert list(TESTS) == sorted(set(TESTS))
    assert not set(SOURCE) & set(TESTS)
    assert len(SOURCE) > 0
    assert len(TESTS) > 0


def test_a_missing_name_is_seen() -> None:
    with pytest.raises(AttributeError):
        _resolve("uidrive.cli.NO_SUCH_NAME")
    with pytest.raises(ModuleNotFoundError):
        _resolve("uidrive_no_such_package.name")
