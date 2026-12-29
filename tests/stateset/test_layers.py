"""Layer rules of the stateset package.

src/stateset imports only the standard library, stateset, `adbwire`, `adbguest`
and the modules of uiprobe in `UIPROBE_MODULES` (of its base and read layers);
a module of `stateset.cli` may also import `uiprobe._clishared`, the parts
every command line shares. Every import counts: at run time, inside a function,
and for type checking only; relative imports are resolved first. So no module
imports uidrive, uicrawl or the command line of another tool, and no module
outside `stateset.cli` imports stateset's own.

Every module can be imported first, in a cold import (every package
unloaded); the command line loads with the other command lines blocked, and the
modules outside `stateset.cli` load with every command line blocked.
`stateset.Device` is `uiprobe.Device` plus the app and vibration mixins. The
clipboard mixin holds stateset's side of the paste route (the helper and the
clipboard) and is not part of that class. `apps.py` and `launch.py` re-export
the names they promise from `uiprobe.device.screen` as the same objects.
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
import stateset.apps
import stateset.launch
import uiprobe
import uiprobe.device.screen
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin
from stateset.vibrate import _VibrateMixin
from uiprobe.device import Device as _ReadDevice

from .cold_import import cold_modules

STATESET_DIR = Path(stateset.__file__).parent
SRC_DIR = STATESET_DIR.parent

# The folders of the packages of which only some modules may be imported, to
# tell a module from a name taken from a module.
PACKAGE_DIRS = {
    "stateset": STATESET_DIR,
    "uiprobe": Path(uiprobe.__file__).parent,
}

# The packages that stateset may import as a whole.
ALLOWED_PACKAGES = frozenset({"adbwire", "adbguest", "stateset"})

# The modules of uiprobe that stateset may import: those that read the device
# and the screen, and the errors.
UIPROBE_MODULES = frozenset(
    {
        "uiprobe.device",
        "uiprobe.device.readstate",
        "uiprobe.device.screen",
        "uiprobe.errors",
    }
)
# Also for the modules of stateset.cli, and for them only.
SHARED_CLI = "uiprobe._clishared"


# Every module of stateset. A new one is added here on purpose, on its side.
LIBRARY = frozenset(
    {
        "stateset",
        "stateset.apps",
        "stateset.clipboard",
        "stateset.device",
        "stateset.launch",
        "stateset.state",
        "stateset.vibrate",
    }
)
COMMAND_LINE = frozenset(
    {"stateset.cli", "stateset.cli.commands", "stateset.cli.parser"}
)


def module_name(path: Path) -> str:
    """Return the importable name of the module of stateset at `path`."""
    parts = list(path.relative_to(SRC_DIR).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def sources() -> list[Path]:
    files = sorted(STATESET_DIR.rglob("*.py"))
    assert len(files) > 8, files
    return files


def is_cli_module(name: str) -> bool:
    return name == "stateset.cli" or name.startswith("stateset.cli.")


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
        for target in targets:
            # ``x.__init__`` is the package ``x`` itself.
            while target.endswith(".__init__"):
                target = target.removesuffix(".__init__")
            found.add(target)
    return found


def problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (module `name`) that the rule forbids."""
    allowed = UIPROBE_MODULES | ({SHARED_CLI} if is_cli_module(name) else set())
    bad = []
    for target in sorted(imported_modules(source, name, package=package)):
        top = target.split(".")[0]
        if is_cli_module(target) and not is_cli_module(name):
            bad.append(target)
        elif top in sys.stdlib_module_names or top in ALLOWED_PACKAGES:
            continue
        elif target not in allowed:
            bad.append(target)
    return bad


def test_every_module_is_listed_on_its_side() -> None:
    names = {module_name(path) for path in sources()}
    assert names == LIBRARY | COMMAND_LINE
    assert {name for name in names if is_cli_module(name)} == COMMAND_LINE


def test_stateset_imports_only_what_the_rule_allows() -> None:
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
        "import uidrive",
        "from uidrive.input import _InputMixin",
        "def f():\n    import uidrive",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uidrive",
        "import uicrawl",
        "from uicrawl.settings import load_settings",
        "def f():\n    from uicrawl import settings",
        "from uiprobe import crawl_run",
        "from uiprobe.crawl import Policy",
        "from uiprobe import cli",
        "from uiprobe.cli import main",
        "from uiprobe.cli.commands import _cmd_dump",
        "def f():\n    from uiprobe.cli import main",
        "from uiprobe._clishared import _emit",
        "from uiprobe import _clishared",
        "import uiprobe._clishared",
        "import uiprobe",
        "from uiprobe import Device",
        "from uiprobe.__init__ import Device",
        "from uiprobe.device import foreground",
        "from uiprobe.model import Screen",
        "from uiprobe import inputwindows",
        "import requests",
    ],
)
def test_the_checker_catches_each_forbidden_import(source: str) -> None:
    assert problems(source, "stateset.apps", package=False), source


@pytest.mark.parametrize(
    "source",
    [
        "from adbwire.pin import _PinMixin",
        "from adbguest.clipjar import DEVICE_JAR",
        "from uiprobe.device import Device",
        "from uiprobe.device.screen import HOME_COMMAND",
        "from uiprobe.device import screen",
        "import uiprobe.device.screen",
        "import uiprobe.device.__init__",
        "from uiprobe.device.readstate import _ReadState",
        "from uiprobe.errors import LaunchFailedError",
        "from uiprobe import errors",
        "from stateset.state import _StateSetState",
        "from .__init__ import Device",
        "from . import state",
        "import re",
    ],
)
def test_the_checker_passes_each_allowed_import(source: str) -> None:
    assert not problems(source, "stateset.apps", package=False), source


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    from stateset.cli.parser import PROGRAM",
        "if TYPE_CHECKING:\n    from .cli.commands import _cmd_launch",
        "from . import cli",
    ],
)
def test_only_the_command_line_imports_statesets_command_line(source: str) -> None:
    assert problems(source, "stateset.apps", package=False), source
    assert not problems(source, "stateset.cli", package=False), source
    absolute = source.replace("from .cli", "from stateset.cli")
    absolute = absolute.replace("from . import", "from stateset import")
    assert not problems(absolute, "stateset.cli.commands", package=False), absolute


def test_only_the_command_line_may_import_the_shared_part() -> None:
    for source in (
        "from uiprobe._clishared import _emit",
        "from uiprobe import _clishared",
        "import uiprobe._clishared",
    ):
        assert not problems(source, "stateset.cli.commands", package=False), source
        assert not problems(source, "stateset.cli", package=True), source
        assert problems(source, "stateset.apps", package=False), source
    for source in ("from uiprobe.cli import main", "from uidrive.cli import main"):
        assert problems(source, "stateset.cli.commands", package=False), source
    # A relative import from the command line is resolved before the check.
    assert not problems("from . import parser", "stateset.cli", package=True)


@pytest.mark.parametrize("name", [module_name(path) for path in sources()])
def test_each_stateset_module_can_be_imported_first(name: str) -> None:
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
        block("uiprobe.cli", "uidrive", "uicrawl")
        for name in mine:
            importlib.import_module(name)


def test_the_modules_below_the_command_line_load_without_any() -> None:
    mine = [n for n in map(module_name, sources()) if not is_cli_module(n)]
    assert len(mine) > 6
    with cold_modules():
        block("uiprobe.cli", SHARED_CLI, "stateset.cli", "uidrive", "uicrawl")
        for name in mine:
            importlib.import_module(name)


STATE_METHODS = frozenset({"launch", "stop_app", "vibrate"})


# The read methods of `uiprobe.Device`, written out: with another one, stateset's
# device offers more, so it is added here on purpose.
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


def test_the_device_is_the_read_device_plus_the_state_mixins() -> None:
    device = stateset.Device
    assert device.__bases__ == (_ReadDevice, _AppsMixin, _VibrateMixin)
    read = public(_ReadDevice)
    assert read == READ_DEVICE_METHODS
    assert not read & STATE_METHODS
    assert public(device) == read | STATE_METHODS
    for name in STATE_METHODS:
        owner = next(cls for cls in device.__mro__ if name in vars(cls))
        assert owner in (_AppsMixin, _VibrateMixin), name
        assert inspect.isfunction(vars(owner)[name]), name
    for name in read:
        assert vars_of(device, name) is vars_of(_ReadDevice, name), name
    # No clipboard method: the helper is for the paste route of another tool.
    assert not issubclass(device, _ClipboardSetMixin)


# The methods of stateset's side of the paste route.
CLIPBOARD_SET_METHODS = frozenset(
    {
        "_time",
        "_dispatch",
        "_helper_jar",
        "_start_helper",
        "_set_clip",
        "_clear_clip",
        "_prove_boot",
        "_stream_failed",
        "_send_stream",
        "_helper_said",
        "_left_behind",
        "_release",
        "_remove_helper",
        "_cleanup_command",
        "_cleanup_shell",
    }
)


def own_methods(cls: type) -> set[str]:
    """Return the methods (static ones included) that `cls` itself defines."""
    return {
        name
        for name, value in vars(cls).items()
        if inspect.isfunction(value) or isinstance(value, staticmethod)
    }


def test_the_clipboard_mixin_holds_exactly_its_side_of_the_paste_route() -> None:
    assert _ClipboardSetMixin.__module__ == "stateset.clipboard"
    assert own_methods(_ClipboardSetMixin) == CLIPBOARD_SET_METHODS


def test_the_type_hints_of_the_device_resolve() -> None:
    # The latest screen is typed only for the type checker, so the class has
    # no run-time annotation that could fail to resolve.
    assert typing.get_type_hints(stateset.Device) == {}
    for name in sorted(public(stateset.Device)):
        value = vars_of(stateset.Device, name)
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)


# The names of `uiprobe.device.screen` that these two modules offer as well.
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


def defined_names(source: str) -> set[str]:
    """Return the names that `source` itself assigns or defines at module level."""
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def test_the_re_exported_names_are_not_defined_here_again() -> None:
    for file, names in (("apps.py", APPS_RE_EXPORTS), ("launch.py", LAUNCH_RE_EXPORTS)):
        source = (STATESET_DIR / file).read_text(encoding="utf-8")
        assert not set(names) & defined_names(source), file


@pytest.mark.parametrize(
    "line",
    ["NAME = 1", "NAME: Final = 1", "def NAME(): ...", "class NAME: ..."],
)
def test_the_finder_sees_each_kind_of_definition(line: str) -> None:
    assert defined_names(f"from other import OTHER\n{line}\n") == {"NAME"}


def declared_in(source: str, name: str) -> set[str]:
    """Return the methods of the class `name` of `source`, also those under a
    condition (for the type checker only), but no function inside a method."""
    todo = [
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.ClassDef) and node.name == name
    ]
    assert len(todo) == 1, name
    found: set[str] = set()
    nodes: list[ast.AST] = list(todo[0].body)
    while nodes:
        node = nodes.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found.add(node.name)
        elif not isinstance(node, ast.ClassDef | ast.Lambda):
            nodes.extend(ast.iter_child_nodes(node))
    return found


def test_the_mixins_replace_nothing_of_the_read_device() -> None:
    # The private ones too: the reads would then run another method.
    read = {
        name
        for cls in _ReadDevice.__mro__
        if cls is not object
        for name, value in vars(cls).items()
        if callable(value) or isinstance(value, property | staticmethod)
    }
    assert {"_screencap", "_launcher_activity", "_shell_text", "serial"} <= read
    for name in read - {"__init_subclass__"}:
        # On the device itself too; it is made with the same arguments.
        assert vars_of(stateset.Device, name) is vars_of(_ReadDevice, name), name
    for mixin in (_AppsMixin, _VibrateMixin, _ClipboardSetMixin):
        assert not set(vars(mixin)) & read - {"__init_subclass__"}, mixin.__name__
        path = Path(inspect.getfile(mixin))
        written = declared_in(path.read_text(encoding="utf-8"), mixin.__name__)
        assert not written & read, mixin.__name__


def test_a_declaration_for_the_type_checker_is_seen() -> None:
    source = (
        "class A:\n"
        "    if TYPE_CHECKING:\n"
        "        def screenshot(self): ...\n"
        "    def launch(self):\n"
        "        def info(): ...\n"
    )
    assert declared_in(source, "A") == {"screenshot", "launch"}


def test_the_vibrate_script_start_is_defined_in_vibrate() -> None:
    source = (STATESET_DIR / "vibrate.py").read_text(encoding="utf-8")
    assert "_SCRIPT_START" in defined_names(source)
