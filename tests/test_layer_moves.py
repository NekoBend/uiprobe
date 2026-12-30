"""Pins where the moved pieces live.

For the package rule, the home command and the send methods it checks the
values (the fixed floor of the pin, once `_CHANGING_COMMANDS`, is checked in
adbwire's own tests), the defining module by parsing the source, and
that `adbwire/state.py` imports none of `apps`, `clipboard`, `gestures` and
`keys` and declares none of the 20 send methods. For the screen
layer it checks that `device/screen.py` defines the eight `_ScreenMixin`
methods, the two functions, the four constants and the launcher parsers and
their constants, and imports no send module, and that `Device` uses the very
function objects of those methods. stateset, which starts apps, takes the
functions, parsers and constants from there.
"""

from __future__ import annotations

import ast
from importlib.util import resolve_name
from pathlib import Path

import adbwire
import uiprobe.device.screen

PACKAGE_DIR = Path(uiprobe.__file__).parent
DEVICE_DIR = PACKAGE_DIR / "device"
ADBWIRE_DIR = Path(adbwire.__file__).parent
# The methods that change the device: those of stateset and uidrive, which have
# repositories of their own.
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
    "stateset.apps",
    "uidrive.clipboard",
    "uidrive.gestures",
    "uidrive.keys",
}
SCREEN_SEND_MODULES = SEND_MODULES | {
    "uidrive.sendstate",
    "stateset.launch",
    "uidrive.input",
    "stateset.vibrate",
    "uidrive.text",
    "stateset.apps",
    "stateset.clipboard",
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


def test_home_command_asks_for_the_home_app() -> None:
    assert uiprobe.device.screen.HOME_COMMAND == (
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
    assert "stateset.apps" in imported_modules(
        "from .apps import DEFAULT_LAUNCH_TIMEOUT\n", package="stateset"
    )
    assert "stateset.apps" in imported_modules(
        "from . import apps\n", package="stateset"
    )
    assert imported_modules("from stateset.apps import X\n") & SEND_MODULES
    assert imported_modules("from uidrive.keys import X\n") & SEND_MODULES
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


def test_package_rule_is_defined_in_packagename_only() -> None:
    home = ADBWIRE_DIR / "packagename.py"
    assert "check_package" in module_defs(home)
    assert {"PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"} <= module_assigns(home)
    others = list(PACKAGE_DIR.rglob("*.py"))
    assert len(others) > 20
    for path in others:
        assert "check_package" not in module_defs(path), path
        assert not {"PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"} & module_assigns(path), (
            path
        )


def test_the_states_below_the_tools_declare_no_send_method() -> None:
    assert not SEND_NAMES & class_declared(ADBWIRE_DIR / "state.py", "_DeviceState")
    assert not SEND_NAMES & class_declared(DEVICE_DIR / "readstate.py", "_ReadState")


def test_screen_reads_are_defined_in_screen() -> None:
    screen = DEVICE_DIR / "screen.py"
    assert class_declared(screen, "_ScreenMixin") == SCREEN_METHODS
    assert module_defs(screen) >= SCREEN_FUNCTIONS
    assert module_assigns(screen) >= SCREEN_CONSTANTS


def test_screen_imports_no_send_module() -> None:
    source = (DEVICE_DIR / "screen.py").read_text(encoding="utf-8")
    assert not imported_modules(source) & SCREEN_SEND_MODULES


def test_device_uses_the_screen_mixin_methods() -> None:
    mixin = uiprobe.device.screen._ScreenMixin
    for name in SCREEN_METHODS:
        assert getattr(uiprobe.device.Device, name) is getattr(mixin, name), name


def test_launcher_parsers_are_defined_in_screen() -> None:
    screen = DEVICE_DIR / "screen.py"
    assert module_defs(screen) >= SCREEN_PARSERS
    assert module_assigns(screen) >= SCREEN_PARSER_CONSTANTS


def test_screen_import_checker_forbids_launch() -> None:
    assert imported_modules(
        "from .launch import _is_component\n", package="stateset"
    ) & (SCREEN_SEND_MODULES)
