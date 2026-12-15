"""Layer rules of the uicrawl package.

Every module under src/uicrawl can be imported first, in a cold import (every
package unloaded), and loads `uiprobe.device`. No module of uicrawl imports the
command line of another tool (`uiprobe.cli`, `stateset.cli`, `uidrive.cli`),
and the checker that tells so finds each such import. `uicrawl.Device` is
`uidrive.Device` plus `stateset.Device`, with every attribute the one the
earlier single `Device` had.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import sys
import typing
from importlib.util import resolve_name
from pathlib import Path

import pytest

import stateset
import uicrawl
import uidrive
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin
from stateset.vibrate import _VibrateMixin
from uicrawl.device import Device
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uiprobe.device import Device as _ReadDevice

from .cold_import import cold_modules

UICRAWL_DIR = Path(uicrawl.__file__).parent
SRC_DIR = UICRAWL_DIR.parent

PACKAGES = frozenset({"adbwire", "adbguest", "stateset", "uidrive", "uicrawl"})

READ_DEVICE_METHODS = frozenset(
    {
        "api_level",
        "can_repin",
        "check_pin",
        "diagnose_tap_window",
        "display_for_image",
        "dump",
        "focused_window",
        "foreground",
        "home_package",
        "identity",
        "info",
        "is_emulator",
        "keyboard_shown",
        "launcher_activity",
        "package_uid",
        "pin_epoch",
        "pin_transport",
        "pin_watch",
        "pinned_identity",
        "reconnects",
        "repins",
        "screenshot",
        "serial",
        "set_pin_watch",
        "transport_id",
        "window_at",
    }
)
SEND_METHODS = frozenset(
    {
        "key",
        "launch",
        "paste_text",
        "scroll",
        "scroll_display",
        "stop_app",
        "swipe",
        "tap",
        "type_text",
        "vibrate",
    }
)
SEND_MIXINS = (
    _InputMixin,
    _ClipboardMixin,
    _ClipboardSetMixin,
    _AppsMixin,
    _VibrateMixin,
)


def vars_of(cls: type, name: str) -> object:
    """Return the attribute `name` as stored in the class that defines it."""
    return next(vars(c)[name] for c in cls.__mro__ if name in vars(c))


def module_name(path: Path) -> str:
    """Return the name of the module at `path`.

    Below uiprobe ("device.pin", "" for the package), or starting with
    ``uicrawl`` ("uicrawl.settings").
    """
    parts = list(path.relative_to(SRC_DIR).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    if parts[0] == "uiprobe":
        parts.pop(0)
    return ".".join(parts)


def is_package_module(name: str) -> bool:
    """Return True when `name` is, or is under, a package of its own."""
    return name.split(".")[0] in PACKAGES


def full_name(name: str) -> str:
    """Return the importable name of the module `name`."""
    if is_package_module(name):
        return name
    return f"uiprobe.{name}" if name else "uiprobe"


def imported_names(source: str, name: str, *, package: bool) -> set[str]:
    """Return every absolute module name that `source` (module `name`) imports.

    Relative imports are resolved; ``from a import b`` counts both ``a`` and
    ``a.b``, since ``b`` may be a module.
    """
    full = full_name(name)
    anchor = full if package else full.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = resolve_name("." * node.level + base, anchor)
            targets = [base, *(f"{base}.{alias.name}" for alias in node.names)]
        for target in targets:
            # ``uiprobe.x.__init__`` is the package ``uiprobe.x`` itself.
            while target.endswith(".__init__"):
                target = target.removesuffix(".__init__")
            found.add(target)
    return found


# The command line package of each tool, as a module name.
TOOL_CLIS = {
    "uiprobe": "uiprobe.cli",
    "stateset": "stateset.cli",
    "uidrive": "uidrive.cli",
    "uicrawl": "uicrawl.cli",
}


def other_cli_imports(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports in `source` (module `name`) of another tool's command
    line: no module may import the command line of a tool it is not part of.
    `uiprobe._clishared`, the part every command line shares, is not one."""
    own = full_name(name).split(".")[0]
    found = []
    for target in sorted(imported_names(source, name, package=package)):
        for tool, cli in TOOL_CLIS.items():
            if tool != own and (target == cli or target.startswith(cli + ".")):
                found.append(target)
    return found


def sources() -> list[Path]:
    files = sorted(UICRAWL_DIR.rglob("*.py"))
    assert len(files) > 10, files
    return files


def test_no_module_imports_another_tools_command_line() -> None:
    bad = {}
    for path in sources():
        name = module_name(path)
        found = other_cli_imports(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_the_command_line_checker_catches_each_other_tool() -> None:
    for name, source in (
        ("uicrawl.cli.crawl_dry", "from uidrive.cli import commands"),
        ("uicrawl.cli", "def f():\n    from uiprobe.cli import main"),
        ("uicrawl.cli.tree", "from stateset import cli"),
    ):
        assert other_cli_imports(source, name, package=False), (name, source)
    for name, source in (
        ("uicrawl.cli.crawl_dry", "from uidrive.configpath import _is_missing"),
        ("uicrawl.cli", "from . import tree"),
    ):
        assert not other_cli_imports(source, name, package=False), (name, source)


@pytest.mark.parametrize("name", [module_name(path) for path in sources()])
def test_each_uicrawl_module_can_be_imported_first(name: str) -> None:
    # Unload every package, then import `name` first.
    with cold_modules():
        importlib.import_module(name)
        assert "uiprobe.device" in sys.modules


# The command line package of the other tools, blocked while uicrawl.cli loads.
OTHER_CLIS = ("uiprobe.cli", "stateset.cli", "uidrive.cli")


def test_the_command_lines_import_with_the_other_command_lines_blocked() -> None:
    # The command line of uicrawl loads with the command line of every other
    # tool blocked: of the above layer it needs only its own modules and
    # `uiprobe._clishared`.
    own = TOOL_CLIS["uicrawl"]
    mine = sorted(
        name
        for name in map(module_name, sources())
        if name == own or name.startswith(own + ".")
    )
    assert len(mine) >= 3
    with cold_modules():
        for cli in OTHER_CLIS:
            assert cli in TOOL_CLIS.values()
            sys.modules[cli] = None  # ty: ignore[invalid-assignment]
        for name in mine:
            importlib.import_module(name)


def test_the_crawl_device_is_both_and_keeps_every_attribute() -> None:
    assert uicrawl.Device is Device
    assert Device.__bases__ == (uidrive.Device, stateset.Device)
    public = {name for name in dir(Device) if not name.startswith("_")}
    assert public == READ_DEVICE_METHODS | SEND_METHODS
    for name in SEND_METHODS:
        owner = next(cls for cls in Device.__mro__ if name in vars(cls))
        assert owner in SEND_MIXINS, name
    # The single Device class before the packages split, rebuilt from the same
    # mixins in the same order: every attribute (private ones included)
    # resolves to the very same object, so the new MRO changes no behaviour.
    before = type("Before", (_ReadDevice, *SEND_MIXINS), {})
    # The class object's own bookkeeping, not behaviour: Python keeps the
    # annotations of a class on it, and before 3.14 reading them makes an empty
    # dict on a class that has none (3.14 caches them as `__annotations_cache__`).
    # Which class holds such a dict depends on what read it first, so the
    # annotations are compared by content below instead.
    machinery = {
        "__doc__",
        "__module__",
        "__qualname__",
        "__firstlineno__",
        "__static_attributes__",
        "__annotations__",
        "__annotations_cache__",
    }
    names = (set(dir(before)) | set(dir(Device))) - machinery
    assert len(names) > 130
    differing = [
        n for n in sorted(names) if vars_of(before, n) is not vars_of(Device, n)
    ]
    assert differing == []
    # The annotations each class declares itself, merged along the MRO as
    # `typing.get_type_hints` merges them: the same names with the same values.
    assert merged_annotations(before) == merged_annotations(Device)


def merged_annotations(cls: type) -> dict[str, object]:
    """Return the annotations of `cls` and of its bases, unevaluated, the
    nearest class winning as in `typing.get_type_hints`."""
    merged: dict[str, object] = {}
    for owner in reversed(cls.__mro__):
        merged.update(inspect.get_annotations(owner))
    return merged


def test_device_type_hints_still_resolve() -> None:
    # The latest screen is typed only for the type checker, so the class has
    # no run-time annotation that could fail to resolve.
    assert typing.get_type_hints(Device) == {}
    typing.get_type_hints(Device.__init__)
    for name in sorted(READ_DEVICE_METHODS | SEND_METHODS):
        value = vars_of(Device, name)
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)
