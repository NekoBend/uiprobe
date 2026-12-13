"""Pins four pieces that were moved to the layer they belong to."""

from __future__ import annotations

import ast
from pathlib import Path

import uiprobe.also_target
import uiprobe.crawl_preview
import uiprobe.device.apps
import uiprobe.device.pin
import uiprobe.packagename

STATE_FILE = Path(uiprobe.__file__).parent / "device" / "state.py"
SEND_MODULES = {
    "uiprobe.device.apps",
    "uiprobe.device.clipboard",
    "uiprobe.device.gestures",
    "uiprobe.device.keys",
}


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


def test_home_command_is_the_one_in_apps() -> None:
    assert uiprobe.also_target.HOME_COMMAND == uiprobe.device.apps.HOME_COMMAND
    assert uiprobe.also_target.HOME_COMMAND == (
        "cmd package resolve-activity --brief"
        " -a android.intent.action.MAIN -c android.intent.category.HOME"
    )


def test_state_imports_no_send_module() -> None:
    tree = ast.parse(STATE_FILE.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not imported & SEND_MODULES
