"""The Python names that moved when the tools were split, and where they are now.

`OLD_NAMES` is the one table: each row is a name that uiprobe offered before
the split and the name to use now (None for one that was private and has no
successor). For each row the new name resolves, the old one raises
`ImportError` or `AttributeError` (there is no compatibility layer), and the
row is in the table of docs/python.md, which lists exactly these rows. The new
names in the tools built on uiprobe, and in adbguest, which only the tools use, are
in repositories of their own, whose packages are not installed here, so they are not
resolved here;
`test_the_new_names_in_other_repositories_are_plain_paths` checks their text.

The table is also checked against the tree before the split (a35fb3f), as
written down in tests/data/base_modules.json: every module of it that no
longer imports has a row, and every public name it had is still at its
module, at the module the table names for a removed one, or in a row of
its own. For a module that is in one of those repositories now, the names it had
are compared with those that the snapshot has for its place there.
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from typing import Final

import pytest

DOCS = Path(__file__).parents[1] / "docs" / "python.md"

OLD_NAMES: Final[tuple[tuple[str, str | None], ...]] = (
    ("uiprobe.Device.tap", "uidrive.Device.tap"),
    ("uiprobe.Device.swipe", "uidrive.Device.swipe"),
    ("uiprobe.Device.scroll", "uidrive.Device.scroll"),
    ("uiprobe.Device.scroll_display", "uidrive.Device.scroll_display"),
    ("uiprobe.Device.key", "uidrive.Device.key"),
    ("uiprobe.Device.type_text", "uidrive.Device.type_text"),
    ("uiprobe.Device.paste_text", "uidrive.Device.paste_text"),
    ("uiprobe.Device.launch", "stateset.Device.launch"),
    ("uiprobe.Device.stop_app", "stateset.Device.stop_app"),
    ("uiprobe.Device.vibrate", "stateset.Device.vibrate"),
    ("uiprobe.crawl_run", "uicrawl.crawl_run"),
    ("uiprobe.CrawlResult", "uicrawl.CrawlResult"),
    ("uiprobe.Progress", "uicrawl.Progress"),
    ("uiprobe.Policy", "uicrawl.Policy"),
    ("uiprobe.Preview", "uicrawl.Preview"),
    ("uiprobe.preview", "uicrawl.preview"),
    ("uiprobe.NotEmulatorError", "uicrawl.NotEmulatorError"),
    ("uiprobe.InputFailedError", "uidrive.InputFailedError"),
    ("uiprobe.errors.InputFailedError", "uidrive.InputFailedError"),
    ("uiprobe.errors.NotEmulatorError", "uicrawl.NotEmulatorError"),
    ("uiprobe.crawl", "uicrawl.crawl"),
    ("uiprobe.crawl.actions", "uicrawl.crawl.actions"),
    ("uiprobe.crawl.engine", "uicrawl.crawl.engine"),
    ("uiprobe.crawl.prints", "uicrawl.crawl.prints"),
    ("uiprobe.crawl.rowpart", "uicrawl.crawl.rowpart"),
    ("uiprobe.crawl_driver", "uicrawl.crawl_driver"),
    ("uiprobe.crawl_driver.constants", "uicrawl.crawl_driver.constants"),
    ("uiprobe.crawl_driver.driver", "uicrawl.crawl_driver.driver"),
    ("uiprobe.crawl_driver.gate", "uicrawl.crawl_driver.gate"),
    ("uiprobe.crawl_driver.helpers", "uicrawl.crawl_driver.helpers"),
    ("uiprobe.crawl_driver.loop", "uicrawl.crawl_driver.loop"),
    ("uiprobe.crawl_driver.observe", "uicrawl.crawl_driver.observe"),
    ("uiprobe.crawl_driver.person", "uicrawl.crawl_driver.person"),
    ("uiprobe.crawl_driver.run", "uicrawl.crawl_driver.run"),
    ("uiprobe.crawl_driver.send", "uicrawl.crawl_driver.send"),
    ("uiprobe.crawl_driver.state", "uicrawl.crawl_driver.state"),
    ("uiprobe.guards", "uicrawl.guards"),
    ("uiprobe.guards.constants", "uicrawl.guards.constants"),
    ("uiprobe.guards.judge", "uicrawl.guards.judge"),
    ("uiprobe.guards.matching", "uicrawl.guards.matching"),
    ("uiprobe.guards.policy", "uicrawl.guards.policy"),
    ("uiprobe.guards.scroll", "uicrawl.guards.scroll"),
    ("uiprobe.guards.switchrows", "uicrawl.guards.switchrows"),
    ("uiprobe.guards.tree", "uicrawl.guards.tree"),
    ("uiprobe.guards.words", "uicrawl.guards.words"),
    ("uiprobe.crawl_preview", "uicrawl.crawl_preview"),
    ("uiprobe.crawl_tree", "uicrawl.crawl_tree"),
    ("uiprobe.also_target", "uicrawl.also_target"),
    ("uiprobe.runlog", "uicrawl.runlog"),
    ("uiprobe.settings", "uicrawl.settings"),
    ("uiprobe.htmlfile", "uicrawl.htmlfile"),
    ("uiprobe.desktop", "uicrawl.desktop"),
    ("uiprobe.device.input", "uidrive.input"),
    ("uiprobe.device.gestures", "uidrive.gestures"),
    ("uiprobe.device.keys", "uidrive.keys"),
    ("uiprobe.device.text", "uidrive.text"),
    ("uiprobe.device.clipboard", "uidrive.clipboard"),
    ("uiprobe.device.sendstate", "uidrive.sendstate"),
    ("uiprobe.device.apps", "stateset.apps"),
    ("uiprobe.device.launch", "stateset.launch"),
    ("uiprobe.device.vibrate", "stateset.vibrate"),
    ("uiprobe.clipjar", "adbguest.clipjar"),
    ("uiprobe.adb", "adbwire.adb"),
    ("uiprobe._json", "adbwire._json"),
    ("uiprobe.packagename", "adbwire.packagename"),
    ("uiprobe.device.pin", "adbwire.pin"),
    ("uiprobe.device.select", "adbwire.select"),
    ("uiprobe.device.state", "adbwire.state"),
    ("uiprobe.device.failure", "adbwire.failure"),
    ("uiprobe.cli.output", None),
    ("uiprobe.cli.uidrive_main", "uidrive.cli.main"),
    ("uiprobe.cli.stateset_main", "stateset.cli.main"),
    ("uiprobe.cli.uicrawl_main", "uicrawl.cli.main"),
    ("uiprobe.UiprobeError.exit_code", None),
    ("uiprobe.UiprobeError.to_dict", None),
    ("uiprobe.errors.ERROR_SCHEMA", None),
    ("uiprobe.errors.USAGE_ERROR", None),
    ("uiprobe.errors.INTERRUPTED", None),
    ("uiprobe.errors.INTERNAL_ERROR", None),
    ("adbwire.errors.UiprobeError", "adbwire.errors.AdbwireError"),
    ("adbwire.errors.ERROR_SCHEMA", None),
    ("uiprobe.cli.crawl_dry", "uicrawl.cli.crawl_dry"),
    ("uiprobe.cli.crawl_press", "uicrawl.cli.crawl_press"),
    ("uiprobe.cli.tree", "uicrawl.cli.tree"),
    ("uiprobe.cli.tree_html", "uicrawl.cli.tree_html"),
    ("uiprobe.cli.tree_texts", "uicrawl.cli.tree_texts"),
    ("uiprobe.settings.DEVICE_WIDE_KEYS", "uidrive.DEVICE_WIDE_KEYS"),
    ("uiprobe.settings.DEVICE_WIDE_KEY_PREFIXES", "uidrive.DEVICE_WIDE_KEY_PREFIXES"),
    ("uiprobe.adb.UiprobeError", "uiprobe.UiprobeError"),
    ("uiprobe.device.pin.UiprobeError", "uiprobe.UiprobeError"),
    ("uiprobe.device.select.UiprobeError", "uiprobe.UiprobeError"),
    ("adbwire.adb.UiprobeError", "adbwire.errors.AdbwireError"),
    ("adbwire.pin.UiprobeError", "adbwire.errors.AdbwireError"),
    ("adbwire.select.UiprobeError", "adbwire.errors.AdbwireError"),
    ("uiprobe.device.AdbClient", "adbwire.adb.AdbClient"),
    ("uiprobe.device.AdbError", "uiprobe.AdbError"),
    ("uiprobe.device.AdbServerUnavailableError", "uiprobe.AdbServerUnavailableError"),
    ("uiprobe.device.ascii_int", "adbwire.adb.ascii_int"),
    ("uiprobe.device.Bounds", "uiprobe.Bounds"),
    ("uiprobe.device.check_package", "adbwire.packagename.check_package"),
    ("uiprobe.device.check_png", "uiprobe.pngfile.check_png"),
    (
        "uiprobe.device.CLEANUP_CLEAR_TIMEOUT",
        "stateset.clipboard.CLEANUP_CLEAR_TIMEOUT",
    ),
    ("uiprobe.device.CLIPBOARD_TEXT_LIMIT", "uidrive.CLIPBOARD_TEXT_LIMIT"),
    ("uiprobe.device.DEFAULT_LAUNCH_TIMEOUT", "stateset.apps.DEFAULT_LAUNCH_TIMEOUT"),
    ("uiprobe.device.DEFAULT_PRESS_MS", "uidrive.gestures.DEFAULT_PRESS_MS"),
    ("uiprobe.device.DEFAULT_SWIPE_MS", "uidrive.gestures.DEFAULT_SWIPE_MS"),
    ("uiprobe.device.DEFAULT_VIBRATE_MS", "stateset.DEFAULT_VIBRATE_MS"),
    ("uiprobe.device.DEVICE_WIDE_KEY_PREFIXES", "uidrive.DEVICE_WIDE_KEY_PREFIXES"),
    ("uiprobe.device.DEVICE_WIDE_KEYS", "uidrive.DEVICE_WIDE_KEYS"),
    ("uiprobe.device.DeviceIdentity", "adbwire.select.DeviceIdentity"),
    ("uiprobe.device.DeviceInfo", "uiprobe.DeviceInfo"),
    ("uiprobe.device.DeviceNotFoundError", "uiprobe.DeviceNotFoundError"),
    ("uiprobe.device.DeviceOfflineError", "uiprobe.DeviceOfflineError"),
    ("uiprobe.device.DeviceUnauthorizedError", "uiprobe.DeviceUnauthorizedError"),
    ("uiprobe.device.diagnose_tap_window", "uiprobe.windowdiag.diagnose_tap_window"),
    ("uiprobe.device.displays_seen", "uiprobe.device.focus.displays_seen"),
    ("uiprobe.device.DisplaySizeUnknownError", "uidrive.DisplaySizeUnknownError"),
    ("uiprobe.device.DUMP_DIRECTORY", "uiprobe.device.reads.DUMP_DIRECTORY"),
    ("uiprobe.device.DUMP_MESSAGE_LIMIT", "uiprobe.device.reads.DUMP_MESSAGE_LIMIT"),
    ("uiprobe.device.DUMP_REASON_LIMIT", "uiprobe.device.reads.DUMP_REASON_LIMIT"),
    ("uiprobe.device.DUMP_TIMEOUT", "uiprobe.device.reads.DUMP_TIMEOUT"),
    ("uiprobe.device.DumpError", "uiprobe.DumpError"),
    ("uiprobe.device.EDIT_TEXT", "uidrive.clipboard.EDIT_TEXT"),
    ("uiprobe.device.Element", "uiprobe.Element"),
    ("uiprobe.device.EXIT_MARKER", "adbwire.failure.EXIT_MARKER"),
    ("uiprobe.device.find_adb", "adbwire.adb.find_adb"),
    ("uiprobe.device.FIXED_DEVICE_KEYS", "uidrive.FIXED_DEVICE_KEYS"),
    ("uiprobe.device.fixed_failure", "uidrive.clipboard.fixed_failure"),
    ("uiprobe.device.FocusedWindow", "uiprobe.device.focus.FocusedWindow"),
    ("uiprobe.device.forget_displays", "uiprobe.device.focus.forget_displays"),
    ("uiprobe.device.HELPER_CLEAR_TIMEOUT", "stateset.clipboard.HELPER_CLEAR_TIMEOUT"),
    ("uiprobe.device.HELPER_COMMAND", "stateset.clipboard.HELPER_COMMAND"),
    ("uiprobe.device.HELPER_START_TIMEOUT", "stateset.clipboard.HELPER_START_TIMEOUT"),
    ("uiprobe.device.IDENTITY_COMMAND", "adbwire.select.IDENTITY_COMMAND"),
    ("uiprobe.device.InputFailedError", "uidrive.InputFailedError"),
    ("uiprobe.device.InputWindow", "uiprobe.inputwindows.InputWindow"),
    ("uiprobe.device.JAR_MAY_REMAIN", "stateset.clipboard.JAR_MAY_REMAIN"),
    ("uiprobe.device.KEY_AFTER_DUMP", "uidrive.clipboard.KEY_AFTER_DUMP"),
    ("uiprobe.device.KEY_ALIASES", "uidrive.KEY_ALIASES"),
    ("uiprobe.device.KNOWN_HELPER_ERRORS", "stateset.clipboard.KNOWN_HELPER_ERRORS"),
    ("uiprobe.device.LAUNCH_POLL_INTERVAL", "stateset.apps.LAUNCH_POLL_INTERVAL"),
    ("uiprobe.device.LAUNCHER_CATEGORY", "uiprobe.device.screen.LAUNCHER_CATEGORY"),
    ("uiprobe.device.LaunchFailedError", "uiprobe.LaunchFailedError"),
    ("uiprobe.device.LONG_PRESS_MS", "uidrive.gestures.LONG_PRESS_MS"),
    ("uiprobe.device.MAIN_ACTION", "stateset.apps.MAIN_ACTION"),
    ("uiprobe.device.MAX_HELPER_NOISE", "stateset.clipboard.MAX_HELPER_NOISE"),
    ("uiprobe.device.MAX_LAUNCH_TIMEOUT", "stateset.launch.MAX_LAUNCH_TIMEOUT"),
    ("uiprobe.device.MAX_PACKAGE_LENGTH", "adbwire.packagename.MAX_PACKAGE_LENGTH"),
    ("uiprobe.device.MAX_PRESS_MS", "uidrive.gestures.MAX_PRESS_MS"),
    ("uiprobe.device.MAX_RECONNECTS", "adbwire.pin.MAX_RECONNECTS"),
    ("uiprobe.device.MAX_REPINS", "adbwire.pin.MAX_REPINS"),
    ("uiprobe.device.MAX_VIBRATE_MS", "stateset.MAX_VIBRATE_MS"),
    ("uiprobe.device.MAX_WHEEL_AMOUNT", "uidrive.gestures.MAX_WHEEL_AMOUNT"),
    ("uiprobe.device.MIN_VIBRATE_API", "stateset.MIN_VIBRATE_API"),
    ("uiprobe.device.MultipleDevicesError", "uiprobe.MultipleDevicesError"),
    ("uiprobe.device.OFFLINE_STATE", "adbwire.select.OFFLINE_STATE"),
    ("uiprobe.device.PACKAGE_PATTERN", "adbwire.packagename.PACKAGE_PATTERN"),
    ("uiprobe.device.PackageUid", "uiprobe.packageuid.PackageUid"),
    ("uiprobe.device.parse_package_uid", "uiprobe.packageuid.parse_package_uid"),
    ("uiprobe.device.parse_uiautomator_dump", "uiprobe.model.parse_uiautomator_dump"),
    ("uiprobe.device.PASTE_KEY", "uidrive.clipboard.PASTE_KEY"),
    ("uiprobe.device.PASTE_WINDOW", "uidrive.PASTE_WINDOW"),
    ("uiprobe.device.PasteInterrupted", "uidrive.PasteInterrupted"),
    ("uiprobe.device.PasteResult", "uidrive.PasteResult"),
    ("uiprobe.device.PIN_NOT_PROVEN", "adbwire.select.PIN_NOT_PROVEN"),
    ("uiprobe.device.PIN_WAIT_STOPPED", "adbwire.pin.PIN_WAIT_STOPPED"),
    ("uiprobe.device.quote_args", "adbwire.adb.quote_args"),
    ("uiprobe.device.read_window_at", "uiprobe.inputwindows.read_window_at"),
    ("uiprobe.device.READY_STATE", "adbwire.select.READY_STATE"),
    ("uiprobe.device.RefusedKeys", "uidrive.RefusedKeys"),
    ("uiprobe.device.REPIN_POLL", "adbwire.pin.REPIN_POLL"),
    ("uiprobe.device.REPIN_WAIT", "adbwire.pin.REPIN_WAIT"),
    ("uiprobe.device.resolve_server_address", "adbwire.adb.resolve_server_address"),
    ("uiprobe.device.ROUTE_LIMIT", "uidrive.ROUTE_LIMIT"),
    ("uiprobe.device.Screen", "uiprobe.Screen"),
    ("uiprobe.device.SCREENSHOT_TIMEOUT", "uiprobe.device.screen.SCREENSHOT_TIMEOUT"),
    ("uiprobe.device.ScreenshotFailedError", "uiprobe.ScreenshotFailedError"),
    ("uiprobe.device.SCROLL_EDGE_PERCENT", "uidrive.gestures.SCROLL_EDGE_PERCENT"),
    ("uiprobe.device.SCROLL_INSET_PERCENT", "uidrive.gestures.SCROLL_INSET_PERCENT"),
    ("uiprobe.device.SEND_STOPPED", "adbwire.pin.SEND_STOPPED"),
    ("uiprobe.device.shorten_activity", "uiprobe.model.shorten_activity"),
    (
        "uiprobe.device.start_blocked_by_environment",
        "adbwire.adb.start_blocked_by_environment",
    ),
    ("uiprobe.device.START_MIN_WAIT", "stateset.START_MIN_WAIT"),
    ("uiprobe.device.SYSTEM_PACKAGE", "stateset.launch.SYSTEM_PACKAGE"),
    ("uiprobe.device.SYSTEM_UI_PACKAGES", "uidrive.SYSTEM_UI_PACKAGES"),
    ("uiprobe.device.TapWindowDiagnosis", "uiprobe.windowdiag.TapWindowDiagnosis"),
    ("uiprobe.device.TextNotTypedError", "uidrive.TextNotTypedError"),
    ("uiprobe.device.TYPE_PIECE_SIZE", "uidrive.TYPE_PIECE_SIZE"),
    ("uiprobe.device.UiprobeError", "uiprobe.UiprobeError"),
    ("uiprobe.device.VibrateResult", "stateset.VibrateResult"),
)


# The packages that have a repository of their own and are not installed here, with
# how many rows lead there.
ROWS_ELSEWHERE = {
    "adbguest": 1,
    "stateset": 24,
    "uicrawl": 46,
    "uidrive": 44,
}


def is_elsewhere(path: str) -> bool:
    """Whether `path` is in a package of `ROWS_ELSEWHERE`."""
    return path.split(".")[0] in ROWS_ELSEWHERE


def resolve(path: str) -> object:
    """Import the longest module prefix of `path`, then get the rest as attributes.

    Raises:
        ImportError: No prefix is a module.
        AttributeError: A part after the module is missing.
    """
    parts = path.split(".")
    for end in range(len(parts), 0, -1):
        name = ".".join(parts[:end])
        try:
            found: object = importlib.import_module(name)
        except ModuleNotFoundError as error:
            if error.name is None or not name.startswith(error.name):
                raise
            continue
        for part in parts[end:]:
            found = getattr(found, part)
        return found
    msg = f"no module in {path}"
    raise ImportError(msg)


@pytest.mark.parametrize(("old", "new"), OLD_NAMES)
def test_the_new_name_resolves_and_the_old_one_does_not(
    old: str, new: str | None
) -> None:
    if new is not None and not is_elsewhere(new):
        resolve(new)
    with pytest.raises((ImportError, AttributeError)):
        resolve(old)


@pytest.mark.parametrize("package", sorted(ROWS_ELSEWHERE))
def test_the_new_names_in_other_repositories_are_plain_paths(package: str) -> None:
    news = [new for _, new in OLD_NAMES if new and new.split(".")[0] == package]
    assert len(news) == ROWS_ELSEWHERE[package]
    for new in news:
        assert re.fullmatch(rf"{package}(\.[A-Za-z_]+)+", new), new


def test_the_resolver_tells_a_missing_name_from_a_missing_module() -> None:
    assert resolve("uiprobe.Device.dump") is not None
    screen = importlib.import_module("uiprobe.device.screen")
    assert resolve("uiprobe.device.screen") is screen
    with pytest.raises(AttributeError):
        resolve("uiprobe.Device.nothing")
    with pytest.raises(ImportError):
        resolve("no_such_package_here.at_all")


def test_the_docs_list_exactly_these_rows() -> None:
    text = DOCS.read_text(encoding="utf-8")
    rows = re.findall(
        r"^\| `((?:uiprobe|adbwire)\.[^`]+)` \| (?:`([^`]+)`|none) \|$",
        text,
        flags=re.MULTILINE,
    )
    assert [(old, new or None) for old, new in rows] == list(OLD_NAMES)


def test_every_old_name_is_listed_once() -> None:
    olds = [old for old, _ in OLD_NAMES]
    assert len(olds) == len(set(olds))


# The module paths and public names of the tree before the split (a35fb3f),
# written down by a script run on a copy of that tree: every module, and
# for each the names that were not imported modules or names of the
# standard library or typing.
BASE = json.loads(
    (Path(__file__).parent / "data" / "base_modules.json").read_text(encoding="utf-8")
)["modules"]
# Modules whose names other than their documented entry points (uiprobe's
# command line: `main` and `run`) were the imports of the implementation.
NOT_API = ("uiprobe.cli",)


def is_gone(module: str) -> bool:
    """Whether `module` cannot be imported here. A package of `ROWS_ELSEWHERE` is
    never imported: it may be installed beside uiprobe."""
    if is_elsewhere(module):
        return True
    try:
        importlib.import_module(module)
    except ModuleNotFoundError:
        return True
    return False


def test_every_removed_module_of_the_base_is_in_the_table() -> None:
    olds = {old for old, _ in OLD_NAMES}
    removed = sorted(m for m in BASE if not is_elsewhere(m) and is_gone(m))
    assert len(removed) > 40
    assert [module for module in removed if module not in olds] == []


def test_every_public_name_of_the_base_still_has_a_place() -> None:
    # A name of a module that stays is still there, or has its own row; a
    # name of a removed module is at the module the table names, or has its
    # own row.
    table = dict(OLD_NAMES)
    missing = []
    elsewhere = dict.fromkeys(ROWS_ELSEWHERE, 0)
    for module, names in sorted(BASE.items()):
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        if is_elsewhere(module):
            continue
        if is_gone(module):
            new = table[module]
            if new is None:
                continue
            if is_elsewhere(new):
                elsewhere[new.split(".")[0]] += 1
                missing += [
                    f"{module}.{name}"
                    for name in names
                    if name not in BASE[new] and f"{module}.{name}" not in table
                ]
                continue
            target = resolve(new)
        else:
            target = importlib.import_module(module)
        missing += [
            f"{module}.{name}"
            for name in names
            if not hasattr(target, name) and f"{module}.{name}" not in table
        ]
    assert missing == []
    assert elsewhere == {"adbguest": 1, "stateset": 3, "uicrawl": 32, "uidrive": 6}


def test_the_base_snapshot_is_the_whole_tree() -> None:
    tops = {module.split(".")[0] for module in BASE}
    assert tops == {"uiprobe", "adbwire", "adbguest", "stateset", "uidrive", "uicrawl"}
    assert "DEVICE_WIDE_KEYS" in BASE["uiprobe.settings"]
    assert len(BASE) > 120
