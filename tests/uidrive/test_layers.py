"""Layer rules of the uidrive package.

src/uidrive imports only the standard library, uidrive, `adbwire`, `adbguest`,
`stateset` (not its command line) and the modules of uiprobe in
`UIPROBE_MODULES`; a module of `uidrive.cli` may also import
`uiprobe._clishared`, the parts every command line shares. Every import counts:
at run time, inside a function, and for type checking only; relative imports
are resolved first. So no module imports uicrawl or the command line of
another tool, and no module outside `uidrive.cli` imports uidrive's own.

Every module can be imported first, in a cold import (every package
unloaded); the modules outside `uidrive.cli` also load with every command
line blocked. `uidrive.Device` is `uiprobe.Device` plus the two input mixins,
and the paste route is split between stateset's clipboard mixin (the helper
and the clipboard) and uidrive's (the field, the paste key and the check of
the result).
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
import uidrive
import uiprobe
from stateset.clipboard import _ClipboardSetMixin
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uidrive.sendstate import _SendState
from uiprobe.device import Device as _ReadDevice

from .cold_import import cold_modules

UIDRIVE_DIR = Path(uidrive.__file__).parent
SRC_DIR = UIDRIVE_DIR.parent

# The folders of the packages of which only some modules may be imported, to
# tell a module from a name taken from a module.
PACKAGE_DIRS = {
    "uidrive": UIDRIVE_DIR,
    "uiprobe": Path(uiprobe.__file__).parent,
    "stateset": Path(stateset.__file__).parent,
}

# The packages that uidrive may import as a whole.
ALLOWED_PACKAGES = frozenset({"adbwire", "adbguest", "stateset", "uidrive"})

# The modules of uiprobe that uidrive may import: those that read the device
# and the screen, and the errors and the model.
UIPROBE_MODULES = frozenset(
    {
        "uiprobe.device",
        "uiprobe.device.focus",
        "uiprobe.device.parse",
        "uiprobe.device.readstate",
        "uiprobe.errors",
        "uiprobe.model",
    }
)
# Also for the modules of uidrive.cli, and for them only.
SHARED_CLI = "uiprobe._clishared"


def module_name(path: Path) -> str:
    """Return the importable name of the module of uidrive at `path`."""
    parts = list(path.relative_to(SRC_DIR).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def sources() -> list[Path]:
    files = sorted(UIDRIVE_DIR.rglob("*.py"))
    assert len(files) > 10, files
    return files


def is_cli_module(name: str) -> bool:
    return name == "uidrive.cli" or name.startswith("uidrive.cli.")


def is_module(name: str) -> bool:
    """Return True when `name` is a module of a package in `PACKAGE_DIRS`."""
    top, *rest = name.split(".")
    if top not in PACKAGE_DIRS:
        return False
    path = PACKAGE_DIRS[top].joinpath(*rest)
    return (path / "__init__.py").is_file() or (
        bool(rest) and path.with_suffix(".py").is_file()
    )


def imported_modules(source: str, name: str, *, package: bool) -> set[str]:
    """Return every absolute module name that `source` (module `name`) imports.

    Relative imports are resolved. ``from a import b`` counts ``a``, and
    ``a.b`` when ``b`` is a module; ``from uiprobe import b`` with modules only
    counts those modules and not the package itself.
    """
    anchor = name if package else name.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = resolve_name("." * node.level + base, anchor)
            names = [f"{base}.{alias.name}" for alias in node.names]
            modules = [target for target in names if is_module(target)]
            only_modules = base == "uiprobe" and len(modules) == len(names)
            targets = modules if only_modules else [base, *modules]
        found.update(target.removesuffix(".__init__") for target in targets)
    return found


def problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (module `name`) that the rule forbids."""
    allowed = UIPROBE_MODULES | ({SHARED_CLI} if is_cli_module(name) else set())
    bad = []
    for target in sorted(imported_modules(source, name, package=package)):
        top = target.split(".")[0]
        others = target == "stateset.cli" or target.startswith("stateset.cli.")
        if others or (is_cli_module(target) and not is_cli_module(name)):
            bad.append(target)
        elif top in sys.stdlib_module_names or top in ALLOWED_PACKAGES:
            continue
        elif target not in allowed:
            bad.append(target)
    return bad


def test_uidrive_imports_only_what_the_rule_allows() -> None:
    bad = {}
    for path in sources():
        name = module_name(path)
        found = problems(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_every_listed_module_of_uiprobe_is_used() -> None:
    used = set()
    for path in sources():
        found = imported_modules(
            path.read_text(encoding="utf-8"),
            module_name(path),
            package=path.name == "__init__.py",
        )
        used |= {target for target in found if target.split(".")[0] == "uiprobe"}
    assert used == UIPROBE_MODULES | {SHARED_CLI}


@pytest.mark.parametrize(
    "source",
    [
        "import uicrawl",
        "from uicrawl.settings import load_settings",
        "def f():\n    from uicrawl import settings",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uicrawl",
        "from uiprobe.cli import main",
        "def f():\n    from uiprobe.cli.parser import _build_parser",
        "from stateset import cli",
        "import stateset.cli.commands",
        "from uiprobe._clishared import _emit",
        "from uiprobe import _clishared",
        "import uiprobe",
        "from uiprobe import Device",
        "from uiprobe.device import screen",
        "from uiprobe.device.screen import HOME_COMMAND",
        "from uiprobe import inputwindows",
        "import requests",
    ],
)
def test_the_checker_catches_each_forbidden_import(source: str) -> None:
    assert problems(source, "uidrive.input", package=False), source


@pytest.mark.parametrize(
    "source",
    [
        "from adbwire.pin import _PinMixin",
        "from adbguest.clipjar import DEVICE_JAR",
        "from stateset.clipboard import _ClipboardSetMixin",
        "from uiprobe.device import Device",
        "from uiprobe.device import focus",
        "from uiprobe.device.parse import _parse_display_size",
        "from uiprobe.device.readstate import _ReadState",
        "from uiprobe.errors import UiprobeError",
        "from uiprobe import errors, model",
        "from uidrive.sendstate import _SendState",
        "from . import sendstate",
        "import re",
    ],
)
def test_the_checker_passes_each_allowed_import(source: str) -> None:
    assert not problems(source, "uidrive.input", package=False), source


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    from uidrive.cli.parser import PROGRAM",
        "if TYPE_CHECKING:\n    from .cli.commands import _cmd_key",
        "from . import cli",
    ],
)
def test_only_the_command_line_imports_uidrives_command_line(source: str) -> None:
    assert problems(source, "uidrive.input", package=False), source
    assert not problems(source, "uidrive.cli", package=False), source
    absolute = source.replace("from .cli", "from uidrive.cli")
    absolute = absolute.replace("from . import", "from uidrive import")
    assert not problems(absolute, "uidrive.cli.commands", package=False), absolute


def test_only_the_command_line_may_import_the_shared_part() -> None:
    for source in (
        "from uiprobe._clishared import _emit",
        "from uiprobe import _clishared",
        "import uiprobe._clishared",
    ):
        assert not problems(source, "uidrive.cli.commands", package=False), source
        assert not problems(source, "uidrive.cli", package=True), source
        assert problems(source, "uidrive.clipboard", package=False), source
    for source in ("from uiprobe.cli import main", "from stateset.cli import main"):
        assert problems(source, "uidrive.cli.commands", package=False), source
    # A relative import from the command line is resolved before the check.
    assert not problems("from . import parser", "uidrive.cli", package=True)


@pytest.mark.parametrize("name", [module_name(path) for path in sources()])
def test_each_uidrive_module_can_be_imported_first(name: str) -> None:
    # Unload every package, then import `name` first.
    with cold_modules():
        importlib.import_module(name)
        assert "uiprobe.device" in sys.modules


def block(*names: str) -> None:
    """Make the import of each module of `names` fail (inside `cold_modules`)."""
    for name in names:
        sys.modules[name] = None  # ty: ignore[invalid-assignment]


def test_the_command_line_imports_with_the_other_command_lines_blocked() -> None:
    mine = [n for n in map(module_name, sources()) if is_cli_module(n)]
    assert len(mine) >= 3
    with cold_modules():
        block("uiprobe.cli", "stateset.cli", "uicrawl")
        for name in mine:
            importlib.import_module(name)


def test_the_modules_below_the_command_line_load_without_any() -> None:
    mine = [n for n in map(module_name, sources()) if not is_cli_module(n)]
    assert len(mine) > 8
    with cold_modules():
        block("uiprobe.cli", SHARED_CLI, "stateset.cli", "uidrive.cli", "uicrawl")
        for name in mine:
            importlib.import_module(name)


INPUT_METHODS = frozenset(
    {"key", "paste_text", "scroll", "scroll_display", "swipe", "tap", "type_text"}
)


# The read methods of `uiprobe.Device` that uidrive's device offers today;
# uiprobe may add more.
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


def vars_of(cls: type, name: str) -> object:
    """Return the attribute `name` as stored in the class that defines it."""
    return next(vars(c)[name] for c in cls.__mro__ if name in vars(c))


def public(cls: type) -> set[str]:
    return {name for name in dir(cls) if not name.startswith("_")}


def test_the_device_is_the_read_device_plus_the_input_mixins() -> None:
    device = uidrive.Device
    assert device.__bases__ == (_ReadDevice, _InputMixin, _ClipboardMixin)
    read = public(_ReadDevice)
    assert public(device) >= READ_DEVICE_METHODS
    assert not read & INPUT_METHODS
    assert public(device) == read | INPUT_METHODS
    for name in INPUT_METHODS:
        owner = next(cls for cls in device.__mro__ if name in vars(cls))
        assert owner in (_InputMixin, _ClipboardMixin), name
        assert inspect.isfunction(vars(owner)[name]), name
    for name in read:
        assert vars_of(device, name) is vars_of(_ReadDevice, name), name
    assert issubclass(device, _ClipboardSetMixin)


# The methods of uidrive's side of the paste route.
PASTE_METHODS = frozenset(
    {
        "paste_text",
        "_route",
        "_guard",
        "_read_field",
        "_read_elements",
        "_focused",
        "_paste_steps",
        "_recheck",
        "_press_paste",
        "_epoch_unmoved",
        "_epoch_moved",
        "_stale_screen",
        "_late_key",
        "_scrub_pin",
        "_sanitised",
        "_interrupted_report",
        "_verify",
        "_not_verified",
    }
)


def own_methods(cls: type) -> set[str]:
    """Return the methods (static ones included) that `cls` itself defines."""
    return {
        name
        for name, value in vars(cls).items()
        if inspect.isfunction(value) or isinstance(value, staticmethod)
    }


def test_the_paste_route_is_split_between_stateset_and_the_input_side() -> None:
    assert _ClipboardMixin.__bases__ == (_SendState, _ClipboardSetMixin)
    assert _ClipboardSetMixin.__module__ == "stateset.clipboard"
    assert _ClipboardMixin.__module__ == "uidrive.clipboard"
    assert own_methods(_ClipboardMixin) == PASTE_METHODS
    # No side replaces a method of the other, and nothing else does either.
    helper_side = own_methods(_ClipboardSetMixin)
    assert {"_set_clip", "_clear_clip", "_remove_helper"} <= helper_side
    assert not helper_side & PASTE_METHODS
    for name in helper_side | PASTE_METHODS:
        owner = next(cls for cls in uidrive.Device.__mro__ if name in vars(cls))
        side = _ClipboardSetMixin if name in helper_side else _ClipboardMixin
        assert owner is side, name


def test_the_type_hints_of_the_device_resolve() -> None:
    # The latest screen is typed only for the type checker, so the class has
    # no run-time annotation that could fail to resolve.
    assert typing.get_type_hints(uidrive.Device) == {}
    for name in sorted(public(uidrive.Device)):
        value = vars_of(uidrive.Device, name)
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)
