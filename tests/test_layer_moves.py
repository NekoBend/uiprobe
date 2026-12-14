"""Pins where the moved pieces live.

For the package rule, the home command, `_CHANGING_COMMANDS` and the send
methods it checks the values, the defining module by parsing the source, and
that `adbwire/state.py` imports none of `apps`, `clipboard`, `gestures` and
`keys` and the 20 send methods are declared by `_SendState`. For the screen
layer it checks that `device/screen.py` defines the eight `_ScreenMixin`
methods, the two functions, the four constants and the launcher parsers and
their constants, and imports no send module; that `Device` uses the very
function objects of those methods and `_AppsMixin` has none of them; and that
`apps.py` and `launch.py` re-export the names they promise as the same objects.
"""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

import adbwire
import stateset.apps
import stateset.launch
import uidrive
import uiprobe.also_target
import uiprobe.crawl_preview
import uiprobe.device.pin
import uiprobe.device.screen
import uiprobe.packagename

PACKAGE_DIR = Path(uiprobe.__file__).parent
DEVICE_DIR = PACKAGE_DIR / "device"
ADBWIRE_DIR = Path(adbwire.__file__).parent
STATESET_DIR = Path(stateset.__file__).parent
UIDRIVE_DIR = Path(uidrive.__file__).parent
SEND_NAMES = {
    "tap",
    "_wheel_scroll",
    "_wheel_supported",
    "swipe",
    "scroll",
    "scroll_display",
    "key",
    "type_text",
    "paste_text",
    "_type_piece",
    "launch",
    "_launch",
    "_launch_component",
    "_start_component",
    "_start_component_after_stop",
    "_check_no_failure",
    "_launch_steps",
    "_start",
    "stop_app",
    "_force_stop",
}
SEND_MODULES = {
    "uiprobe.device.apps",
    "uiprobe.device.clipboard",
    "uiprobe.device.gestures",
    "uiprobe.device.keys",
    "uidrive.clipboard",
    "uidrive.gestures",
    "uidrive.keys",
}
SCREEN_SEND_MODULES = SEND_MODULES | {
    "uiprobe.device.sendstate",
    "uiprobe.device.launch",
    "uiprobe.device.input",
    "uiprobe.device.vibrate",
    "uiprobe.device.text",
    "uidrive.input",
    "uidrive.sendstate",
    "uidrive.text",
    "stateset.apps",
    "stateset.clipboard",
    "stateset.launch",
    "stateset.vibrate",
}
SCREEN_METHODS = {
    "screenshot",
    "_screenshot_and_display",
    "_screencap",
    "_screenshot_failure",
    "display_for_image",
    "launcher_activity",
    "_launcher_activity",
    "home_package",
}
SCREEN_FUNCTIONS = {"_png_error", "_stock_screenshot"}
SCREEN_PARSERS = {"_launcher_component", "_home_package", "_is_component"}
SCREEN_PARSER_CONSTANTS = {"_RESOLVE_INFO", "_CLASS_NAME", "_MAX_CLASS_NAME"}
SCREEN_CONSTANTS = {
    "HOME_COMMAND",
    "MULTIPLE_DISPLAYS_WARNING",
    "LAUNCHER_CATEGORY",
    "SCREENSHOT_TIMEOUT",
}
APPS_RE_EXPORTS = (
    "HOME_COMMAND",
    "LAUNCHER_CATEGORY",
    "MULTIPLE_DISPLAYS_WARNING",
    "SCREENSHOT_TIMEOUT",
    "_png_error",
    "_stock_screenshot",
)
LAUNCH_RE_EXPORTS = (
    "_launcher_component",
    "_home_package",
    "_is_component",
    "_RESOLVE_INFO",
    "_CLASS_NAME",
    "_MAX_CLASS_NAME",
)


def test_package_rule_is_one_object_under_both_names() -> None:
    assert uiprobe.crawl_preview.check_package is uiprobe.packagename.check_package
    assert uiprobe.crawl_preview.PACKAGE_PATTERN is uiprobe.packagename.PACKAGE_PATTERN
    assert (
        uiprobe.crawl_preview.MAX_PACKAGE_LENGTH
        is uiprobe.packagename.MAX_PACKAGE_LENGTH
    )
    for name in ("check_package", "PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"):
        assert name in uiprobe.crawl_preview.__all__


def test_changing_commands_keep_their_four_entries() -> None:
    assert uiprobe.device.pin._CHANGING_COMMANDS == (
        "input ",
        "monkey ",
        "am ",
        "nl=$(echo; echo .); nl=${nl%.};"
        ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
        ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
        ' case "$sdk" in ',
    )


def test_home_command_is_the_one_in_screen() -> None:
    assert uiprobe.also_target.HOME_COMMAND == uiprobe.device.screen.HOME_COMMAND
    assert uiprobe.also_target.HOME_COMMAND == (
        "cmd package resolve-activity --brief"
        " -a android.intent.action.MAIN -c android.intent.category.HOME"
    )


def imported_modules(source: str, package: str = "uiprobe.device") -> set[str]:
    """Every module and imported name `source` imports, relative imports resolved."""
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = (
                resolve_name("." * node.level + (node.module or ""), package)
                if node.level
                else node.module or ""
            )
            imported.add(base)
            imported.update(f"{base}.{a.name}" for a in node.names)
    return imported


def test_state_imports_no_send_module() -> None:
    source = (ADBWIRE_DIR / "state.py").read_text(encoding="utf-8")
    assert not imported_modules(source) & SEND_MODULES


def test_import_checker_catches_relative_imports() -> None:
    assert "uiprobe.device.apps" in imported_modules(
        "from .apps import DEFAULT_LAUNCH_TIMEOUT\n"
    )
    assert "uiprobe.device.clipboard" in imported_modules("from . import clipboard\n")
    assert imported_modules("from uiprobe.device.keys import X\n") & SEND_MODULES
    assert not imported_modules("from .pin import X\n") & SEND_MODULES


def module_assigns(path: Path) -> set[str]:
    """Names assigned at module level in the file."""
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def module_defs(path: Path) -> set[str]:
    """Functions and classes defined at module level in the file."""
    return {
        n.name
        for n in ast.parse(path.read_text(encoding="utf-8")).body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    }


def class_declared(path: Path, class_name: str) -> set[str]:
    """Method names declared anywhere in the class body, TYPE_CHECKING included."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {
                n.name
                for n in ast.walk(node)
                if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
            }
    raise AssertionError(f"{class_name} not found in {path}")


def test_script_start_is_assigned_in_pin_only() -> None:
    assert "_SCRIPT_START" in module_assigns(ADBWIRE_DIR / "pin.py")
    assert "_SCRIPT_START" not in module_assigns(STATESET_DIR / "vibrate.py")


def test_home_command_is_assigned_in_screen_only() -> None:
    assert "HOME_COMMAND" in module_assigns(DEVICE_DIR / "screen.py")
    assert "HOME_COMMAND" not in module_assigns(STATESET_DIR / "apps.py")
    assert "HOME_COMMAND" not in module_assigns(PACKAGE_DIR / "also_target.py")


def test_package_rule_is_defined_in_packagename_only() -> None:
    home, old = ADBWIRE_DIR / "packagename.py", PACKAGE_DIR / "crawl_preview.py"
    assert "check_package" in module_defs(home)
    assert {"PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"} <= module_assigns(home)
    assert "check_package" not in module_defs(old)
    assert not {"PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"} & module_assigns(old)


def test_send_declarations_are_in_sendstate_only() -> None:
    declared = class_declared(UIDRIVE_DIR / "sendstate.py", "_SendState")
    assert declared == SEND_NAMES
    assert not SEND_NAMES & class_declared(ADBWIRE_DIR / "state.py", "_DeviceState")


def test_screen_reads_are_defined_in_screen_only() -> None:
    screen, apps = DEVICE_DIR / "screen.py", STATESET_DIR / "apps.py"
    assert class_declared(screen, "_ScreenMixin") == SCREEN_METHODS
    assert not SCREEN_METHODS & class_declared(apps, "_AppsMixin")
    assert module_defs(screen) >= SCREEN_FUNCTIONS
    assert not SCREEN_FUNCTIONS & module_defs(apps)
    assert module_assigns(screen) >= SCREEN_CONSTANTS
    assert not SCREEN_CONSTANTS & module_assigns(apps)


def test_screen_imports_no_send_module() -> None:
    source = (DEVICE_DIR / "screen.py").read_text(encoding="utf-8")
    assert not imported_modules(source) & SCREEN_SEND_MODULES


def test_device_uses_the_screen_mixin_methods() -> None:
    mixin, apps_mixin = (
        uiprobe.device.screen._ScreenMixin,
        vars(stateset.apps._AppsMixin),
    )
    for name in SCREEN_METHODS:
        assert getattr(uiprobe.device.Device, name) is getattr(mixin, name), name
        assert name not in apps_mixin, name


def test_apps_re_exports_the_screen_names() -> None:
    for name in APPS_RE_EXPORTS:
        assert getattr(stateset.apps, name) is getattr(uiprobe.device.screen, name), (
            name
        )


def test_launch_re_exports_the_launcher_parsers() -> None:
    for name in LAUNCH_RE_EXPORTS:
        assert getattr(stateset.launch, name) is getattr(uiprobe.device.screen, name), (
            name
        )


def test_launcher_parsers_are_defined_in_screen_only() -> None:
    screen, launch = DEVICE_DIR / "screen.py", DEVICE_DIR / "launch.py"
    assert module_defs(screen) >= SCREEN_PARSERS
    assert not SCREEN_PARSERS & module_defs(launch)
    assert module_assigns(screen) >= SCREEN_PARSER_CONSTANTS
    assert not SCREEN_PARSER_CONSTANTS & module_assigns(launch)


def test_screen_import_checker_forbids_launch() -> None:
    assert imported_modules("from .launch import _is_component\n") & (
        SCREEN_SEND_MODULES
    )
