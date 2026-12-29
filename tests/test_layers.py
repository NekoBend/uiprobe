"""The layers of uiprobe and the direction of its imports.

Every module under src/uiprobe has a layer in `LAYERS`: base (`errors`), read
(reads the device and the screen: uiprobe itself, its `device` package and the
read modules) or above (the command line: `cli` and `_clishared`).
A module may import only modules of its own layer or of a layer before it in
that order. Every import counts: at run time, inside a function, and for
type checking only; relative imports are resolved first. A module missing
from the table fails, so a new module has to pick a layer. Names in `LAYERS`
are below uiprobe ("device.screen", "" for the package).

uiprobe imports only itself, the standard library and `adbwire`, the adb transport
and the pin, which is a dependency below all layers. The tools that are built on
uiprobe and change a device (`TOOLS`) have repositories of their own and depend on
it, so no module here may import them, and a cold ``import uiprobe`` loads none.
No layer here changes the device: tests/test_read_only_requests.py checks that every
request is a read, and tests/test_pin_floor.py that no module declares a request
that changes it.

`uiprobe.Device` is built from the pin and the read mixins only.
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

import uiprobe
from adbwire.pin import _PinMixin
from uiprobe.device import Device as _ReadDevice
from uiprobe.device.foreground import _ForegroundMixin
from uiprobe.device.reads import _ReadsMixin
from uiprobe.device.screen import _ScreenMixin

SOURCE_DIR = Path(uiprobe.__file__).parent

ORDER = ("base", "read", "above")
# The tools that are built on uiprobe and have repositories of their own. No module
# here may import them: that would be a circle.
TOOLS = ("stateset", "uicrawl", "uidrive")
# uiprobe, adbwire, the tools and a package that they use, which may be installed
# beside uiprobe: a cold import unloads all of them, so that no module of one keeps
# an object of another from before.
EVERY_PACKAGE = frozenset({"adbguest", "adbwire", "uiprobe", *TOOLS})

BASE = ("errors",)
READ = (
    "",  # the package itself
    "device",
    "device.displays",
    "device.focus",
    "device.foreground",
    "device.listing",
    "device.parse",
    "device.readdevice",
    "device.reads",
    "device.readstate",
    "device.screen",
    "inputwindows",
    "model",
    "packageuid",
    "pngfile",
    "windowdiag",
)
ABOVE = (
    "_clishared",  # the parts that the tools' command lines share with uiprobe's
    "cli",
    "cli.commands",
    "cli.diagnose",
    "cli.name",
    "cli.parser",
)
LAYERS = {
    **dict.fromkeys(BASE, "base"),
    **dict.fromkeys(READ, "read"),
    **dict.fromkeys(ABOVE, "above"),
}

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
# The methods that change the device, which stateset and uidrive add in their own
# repositories. The Device of uiprobe has none of them.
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
READ_MIXINS = (_PinMixin, _ReadsMixin, _ForegroundMixin, _ScreenMixin)


def is_method_or_property(value: object) -> bool:
    return inspect.isfunction(value) or isinstance(value, property)


def module_name(path: Path) -> str:
    """Return the name of `path` in `LAYERS` ("device.screen", "" for the package)."""
    parts = path.relative_to(SOURCE_DIR).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def full_name(name: str) -> str:
    """Return the importable name of the module `name` in `LAYERS`."""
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


def imported_modules(source: str, name: str, *, package: bool) -> set[str]:
    """Return every module of uiprobe that `source` (module `name`) imports, named
    as in `LAYERS`."""
    found: set[str] = set()
    for target in imported_names(source, name, package=package):
        if target == "uiprobe":
            found.add("")
        elif target.startswith("uiprobe."):
            found.add(target.removeprefix("uiprobe."))
    return found


def layer_of(module: str) -> str | None:
    """Return the layer of `module`, or of the module that holds a name in it."""
    while module not in LAYERS and "." in module:
        module = module.rpartition(".")[0]
    return LAYERS.get(module)


def violations(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` that reach a later layer."""
    own = ORDER.index(LAYERS[name])
    bad = []
    for target in sorted(imported_modules(source, name, package=package)):
        layer = layer_of(target)
        if layer is not None and ORDER.index(layer) > own:
            bad.append(
                f"{name or 'uiprobe'} ({LAYERS[name]}) imports {target} ({layer})"
            )
    return bad


def sources() -> list[Path]:
    return sorted(SOURCE_DIR.rglob("*.py"))


def test_every_module_has_a_layer() -> None:
    names = {module_name(path) for path in sources()}
    assert names == set(LAYERS), (
        f"missing: {sorted(names - set(LAYERS))}, gone: {sorted(set(LAYERS) - names)}"
    )


def test_no_module_imports_a_later_layer() -> None:
    bad = []
    for path in sources():
        name = module_name(path)
        bad += violations(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
    assert bad == []


def uiprobe_problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (a module of uiprobe) that are not
    `adbwire`, uiprobe or the standard library."""
    return sorted(
        target
        for target in imported_names(source, name, package=package)
        if target.split(".")[0] not in {"adbwire", "uiprobe"}
        and target.split(".")[0] not in sys.stdlib_module_names
    )


def test_uiprobe_imports_only_adbwire() -> None:
    bad = {}
    for path in sources():
        name = module_name(path)
        found = uiprobe_problems(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


@pytest.mark.parametrize("package", [*TOOLS, "adbguest", "requests"])
def test_the_checker_catches_each_import_of_another_package(package: str) -> None:
    # In every module, the command line included.
    for name in ("", "device", "device.screen", "model", "_clishared", "cli.commands"):
        for source in (
            f"import {package}",
            f"import {package}.part",
            f"from {package} import part",
            f"from {package}.part import _Name",
            f"def f():\n    from {package}.part import x",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
            f"    import {package}",
        ):
            assert uiprobe_problems(source, name, package=False), (source, name)


def test_the_checker_allows_adbwire_uiprobe_and_the_standard_library() -> None:
    for source in (
        "from adbwire.pin import _PinMixin",
        "from uiprobe.model import Screen",
        "from . import screen",
        "import re",
    ):
        assert not uiprobe_problems(source, "device.screen", package=False), source


def test_a_cold_import_of_uiprobe_loads_no_other_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unload every package (the originals come back when the test ends),
    # then import uiprobe alone: no module of a tool is loaded, so nothing that
    # sends or crawls is.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module("uiprobe")
    loaded = sorted(n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE)
    assert {n.split(".")[0] for n in loaded} == {"uiprobe", "adbwire"}, loaded
    assert "uiprobe.device" in loaded
    assert not [n for n in loaded if n.startswith(("uiprobe.cli", "uiprobe._cli"))]


def source_of(name: str) -> Path:
    """Return the file of the module `name` in `LAYERS`."""
    parts = full_name(name).split(".")
    folder = SOURCE_DIR.parent.joinpath(*parts)
    return folder / "__init__.py" if folder.is_dir() else folder.with_suffix(".py")


def reached_modules(source: str, name: str) -> set[str]:
    """Return every module of `LAYERS` that `source` (module `name`) imports,
    directly or through the modules it imports, and so on.

    A name imported from a module counts as that module.
    """
    seen: set[str] = set()
    todo = [(source, name)]
    while todo:
        text, current = todo.pop()
        package = source_of(current).name == "__init__.py"
        for target in imported_modules(text, current, package=package):
            module = target
            while module not in LAYERS and "." in module:
                module = module.rpartition(".")[0]
            if module not in LAYERS or module in seen:
                continue
            seen.add(module)
            if module:
                todo.append((source_of(module).read_text(encoding="utf-8"), module))
    return seen


def test_the_diagnose_command_reaches_only_the_name_of_the_command_line() -> None:
    # ``uiprobe diagnose`` reads the window list only: the window tests that
    # the crawler uses too are in the read layer.
    source = source_of("cli.diagnose").read_text(encoding="utf-8")
    reached = reached_modules(source, "cli.diagnose")
    assert "inputwindows" in reached
    # It takes only the program's name from the command line (`cli.name`).
    assert not reached & {"cli", "cli.commands", "cli.parser"}
    assert "cli.name" in reached


def test_the_reached_modules_follow_every_import() -> None:
    for source in (
        "from uiprobe.cli.commands import _cmd_dump",
        "import uiprobe.cli.commands",
        "from .commands import _cmd_dump",
        "def f():\n    from uiprobe.cli.commands import _cmd_dump",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    import uiprobe.cli.commands",
        "from uiprobe.cli import main",  # through another module
    ):
        assert "cli.commands" in reached_modules(source, "cli.diagnose"), source
    for source in ("from uiprobe.device import Device", "import uiprobe", "import re"):
        assert "cli.commands" not in reached_modules(source, "cli.diagnose"), source


def test_the_command_line_imports_with_the_tools_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The words that moved name a tool only as text.
    for name in (*TOOLS, "adbguest"):
        monkeypatch.setitem(sys.modules, name, None)
    # Importing the command line afresh rebinds `cli` on its package; put the
    # loaded one back afterwards, with the entries of sys.modules.
    monkeypatch.setattr(uiprobe, "cli", importlib.import_module("uiprobe.cli"))
    for name in [n for n in sys.modules if (n + ".").startswith("uiprobe.cli.")]:
        monkeypatch.delitem(sys.modules, name)
    mine = [full_name(n) for n in LAYERS if (n + ".").startswith("cli.")]
    assert len(mine) >= 3
    for name in sorted(mine):
        importlib.import_module(name)


def test_the_checker_catches_each_kind_of_import() -> None:
    # A read module that reaches a later layer in each way an import can.
    cases = [
        "from uiprobe.cli.commands import _cmd_dump",
        "import uiprobe.cli.commands",
        "from uiprobe import cli",
        "from ..cli import commands",
        "from .. import _clishared",
        "def f():\n    from uiprobe._clishared import _emit",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from uiprobe._clishared import _Program",
    ]
    for source in cases:
        assert violations(source, "device.screen", package=False), source
    # So does a base module that reaches the read layer or the one above.
    for source in ("from uiprobe.model import Screen", "from uiprobe.cli import run"):
        assert violations(source, "errors", package=False), source
    # A package's own __init__ is the package, by name or relatively: from a
    # base module, uiprobe (read) is a later layer.
    for source in (
        "from uiprobe.__init__ import Device",
        "from .__init__ import Device",
        "import uiprobe.device.__init__",
    ):
        assert violations(source, "errors", package=False), source
    # A submodule named in a from-import is itself a target.
    assert "cli.commands" in imported_modules(
        "from uiprobe.cli import commands", "device.screen", package=False
    )
    assert "device.focus" in imported_modules(
        "from . import focus", "device.screen", package=False
    )
    # Allowed directions.
    assert not violations(
        "from .focus import FocusedWindow", "device.screen", package=False
    )
    assert not violations(
        "from uiprobe.device import Device", "cli.commands", package=False
    )


def test_read_device_is_built_from_the_pin_and_the_read_mixins() -> None:
    names = [cls.__name__ for cls in _ReadDevice.__mro__]
    assert names == [
        "Device",
        "_PinMixin",
        "_ReadsMixin",
        "_ForegroundMixin",
        "_ScreenMixin",
        "_ReadState",
        "_DeviceState",
        "object",
    ]
    assert _ReadDevice is uiprobe.Device
    assert _ReadDevice.__bases__ == READ_MIXINS
    public = {name for name in dir(_ReadDevice) if not name.startswith("_")}
    assert public == READ_DEVICE_METHODS
    for name in READ_DEVICE_METHODS:
        owner = next(cls for cls in _ReadDevice.__mro__ if name in vars(cls))
        assert owner in READ_MIXINS, name
        assert is_method_or_property(vars(owner)[name]), name
    for name in SEND_METHODS:
        assert not hasattr(_ReadDevice, name), name


def test_device_type_hints_still_resolve() -> None:
    # The latest screen is typed only for the type checker, so the class has
    # no run-time annotation that could fail to resolve.
    for name in sorted(READ_DEVICE_METHODS):
        value = next(vars(c)[name] for c in _ReadDevice.__mro__ if name in vars(c))
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)
    assert typing.get_type_hints(_ReadDevice) == {}


def test_the_layer_table_in_the_docs_matches() -> None:
    text = (SOURCE_DIR.parents[1] / "docs" / "development.md").read_text(
        encoding="utf-8"
    )
    table: dict[str, list[str]] = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0] in ORDER:
            table[cells[0]] = [
                module_name(SOURCE_DIR.parents[1] / path.strip("` "))
                for path in cells[2].split(",")
            ]
    expected = {
        layer: sorted(name for name, own in LAYERS.items() if own == layer)
        for layer in ORDER
    }
    assert {layer: sorted(names) for layer, names in table.items()} == expected
