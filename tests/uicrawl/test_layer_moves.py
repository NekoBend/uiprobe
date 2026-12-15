"""Pins where the pieces of uicrawl that moved out of other packages live.

The package rule of `uicrawl.crawl_preview` is the very object of
`adbwire.packagename` and `crawl_preview.py` neither defines nor assigns it;
the home command of `uicrawl.also_target` is the one of `uiprobe.device.screen`
and `also_target.py` does not assign it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import adbwire.packagename
import uicrawl
import uicrawl.also_target
import uicrawl.crawl_preview
import uiprobe.device.screen

UICRAWL_DIR = Path(uicrawl.__file__).parent


def test_package_rule_is_one_object_under_both_names() -> None:
    crawl_preview = uicrawl.crawl_preview
    packagename = adbwire.packagename
    assert crawl_preview.check_package is packagename.check_package
    assert crawl_preview.PACKAGE_PATTERN is packagename.PACKAGE_PATTERN
    assert crawl_preview.MAX_PACKAGE_LENGTH is packagename.MAX_PACKAGE_LENGTH
    for name in ("check_package", "PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"):
        assert name in crawl_preview.__all__


def test_home_command_is_the_one_in_screen() -> None:
    assert uicrawl.also_target.HOME_COMMAND == uiprobe.device.screen.HOME_COMMAND
    assert uicrawl.also_target.HOME_COMMAND == (
        "cmd package resolve-activity --brief"
        " -a android.intent.action.MAIN -c android.intent.category.HOME"
    )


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


def test_home_command_is_assigned_in_screen_only() -> None:
    assert "HOME_COMMAND" not in module_assigns(UICRAWL_DIR / "also_target.py")


def test_package_rule_is_defined_in_packagename_only() -> None:
    old = UICRAWL_DIR / "crawl_preview.py"
    assert "check_package" not in module_defs(old)
    assert not {"PACKAGE_PATTERN", "MAX_PACKAGE_LENGTH"} & module_assigns(old)
