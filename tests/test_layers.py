"""The layers of uiprobe and its sibling packages and the direction of their imports.

Every module under src/uiprobe, src/adbwire, src/adbguest, src/stateset,
src/uidrive and src/uicrawl has a layer in `LAYERS`: base (the adb transport
and the pin, which is the whole `adbwire` package, and uiprobe's `errors`),
read (reads the device and the screen: uiprobe itself, its `device` package
and the read modules), send (changes the device: `adbguest`, the helpers
placed on a device, `stateset`, the app start and stop, the vibration and
the clipboard helper, and `uidrive`, the input) or above (the crawl and the
command lines: the `uicrawl` package and uiprobe's `cli` and `_clishared`).
A module may import only modules of its own layer or of a layer before it in
that order. Every import counts: at run time, inside a function, and for
type checking only; relative imports are resolved first. A module missing
from the table fails, so a new module has to pick a layer. Names in `LAYERS`
are below uiprobe ("device.screen", "" for the package), or start with
``adbwire`` ("adbwire.pin"), ``adbguest`` ("adbguest.clipjar"), ``stateset``
("stateset.apps"), ``uidrive`` ("uidrive.input") or ``uicrawl``
("uicrawl.settings").

The packages: `adbwire` imports nothing of uiprobe at all, whatever the
layers say. `adbguest` imports nothing of uiprobe either, and nothing but
`adbwire` and the standard library. uiprobe imports only `adbwire`, uiprobe
and the standard library, so a cold ``import uiprobe`` loads no module of
`stateset`, `uidrive`, `uicrawl` or `adbguest`.
`stateset` may import `adbwire`, `adbguest`, the standard library and the base
and read layers of uiprobe; it must import nothing above and no `uidrive`.
`uidrive` may import `adbwire`, `adbguest`, `stateset`, the standard library and
the base and read layers of uiprobe, and nothing above.
Each of the two has a command line of its own (`stateset.cli`, `uidrive.cli`)
in the above layer, which may also import `uiprobe._clishared`, the parts
every command line shares, and nothing else of the above layer.
No module imports the command line of a tool it is not part of
(`uiprobe.cli`, `stateset.cli`, `uidrive.cli`, `uicrawl.cli`); each command
line also loads with the others blocked.
`uicrawl` may import every other package. Nothing outside it may import it.
The command line of ``uiprobe diagnose`` (`cli.diagnose`) reaches no module
of `uicrawl` through its imports, nor through theirs.

`uiprobe.Device` is built from the pin and the read mixins only.
`uidrive.Device` is `uiprobe.Device` plus the input mixins, `stateset.Device`
is `uiprobe.Device` plus the app and vibration mixins, and `uicrawl.Device` is
both, with every attribute the one the earlier single `Device` had. The
paste route is split between the two sides: stateset's clipboard mixin holds
the helper (its push, its run, the text on the clipboard, the clear and the
clean-up), and uidrive's clipboard mixin (the input side) is built on it and
holds the checks of the field, the paste key and the check of the result.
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

import adbguest
import adbwire
import stateset
import uicrawl
import uidrive
import uiprobe
from adbwire.pin import _PinMixin
from stateset.apps import _AppsMixin
from stateset.clipboard import _ClipboardSetMixin
from stateset.vibrate import _VibrateMixin
from uicrawl import Device
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uidrive.sendstate import _SendState
from uiprobe.device import Device as _ReadDevice
from uiprobe.device.foreground import _ForegroundMixin
from uiprobe.device.reads import _ReadsMixin
from uiprobe.device.screen import _ScreenMixin

SOURCE_DIR = Path(uiprobe.__file__).parent
ADBWIRE_DIR = Path(adbwire.__file__).parent
ADBGUEST_DIR = Path(adbguest.__file__).parent
STATESET_DIR = Path(stateset.__file__).parent
UIDRIVE_DIR = Path(uidrive.__file__).parent
UICRAWL_DIR = Path(uicrawl.__file__).parent
SRC_DIR = SOURCE_DIR.parent

ORDER = ("base", "read", "send", "above")
PACKAGES = frozenset({"adbwire", "adbguest", "stateset", "uidrive", "uicrawl"})
# Every top-level package of the wheel: a cold import unloads all of them, so
# that no module of one keeps an object of another from before.
EVERY_PACKAGE = PACKAGES | {"uiprobe"}

ADBWIRE = (
    "adbwire",  # the package itself
    "adbwire._json",
    "adbwire.adb",
    "adbwire.errors",
    "adbwire.failure",
    "adbwire.packagename",
    "adbwire.pin",
    "adbwire.select",
    "adbwire.state",
)
BASE = (
    *ADBWIRE,
    "errors",
)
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
ADBGUEST = (
    "adbguest",  # the package itself
    "adbguest.clipjar",
)
STATESET = (
    "stateset",  # the package itself
    "stateset.apps",
    "stateset.clipboard",
    "stateset.device",
    "stateset.launch",
    "stateset.state",
    "stateset.vibrate",
)
UIDRIVE = (
    "uidrive",  # the package itself
    "uidrive.clipboard",
    "uidrive.configpath",
    "uidrive.device",
    "uidrive.gestures",
    "uidrive.input",
    "uidrive.keyrules",
    "uidrive.keys",
    "uidrive.sendstate",
    "uidrive.settingsfile",
    "uidrive.text",
)
SEND = (
    *ADBGUEST,
    *STATESET,
    *UIDRIVE,
)
UICRAWL = (
    "uicrawl",  # the package itself
    "uicrawl.also_target",
    "uicrawl.crawl",
    "uicrawl.crawl.actions",
    "uicrawl.crawl.engine",
    "uicrawl.crawl.prints",
    "uicrawl.crawl.rowpart",
    "uicrawl.crawl_driver",
    "uicrawl.crawl_driver.constants",
    "uicrawl.crawl_driver.driver",
    "uicrawl.crawl_driver.gate",
    "uicrawl.crawl_driver.helpers",
    "uicrawl.crawl_driver.loop",
    "uicrawl.crawl_driver.observe",
    "uicrawl.crawl_driver.person",
    "uicrawl.crawl_driver.run",
    "uicrawl.crawl_driver.send",
    "uicrawl.crawl_driver.state",
    "uicrawl.crawl_preview",
    "uicrawl.crawl_tree",
    "uicrawl.desktop",
    "uicrawl.device",
    "uicrawl.errors",
    "uicrawl.guards",
    "uicrawl.guards.constants",
    "uicrawl.guards.judge",
    "uicrawl.guards.matching",
    "uicrawl.guards.policy",
    "uicrawl.guards.scroll",
    "uicrawl.guards.switchrows",
    "uicrawl.guards.tree",
    "uicrawl.guards.words",
    "uicrawl.htmlfile",
    "uicrawl.runlog",
    "uicrawl.settings",
)
# The command lines: uiprobe's, the parts they all share, and those of
# stateset, uidrive and uicrawl (each in its own package, in the above layer).
CLI = (
    "_clishared",  # the parts that the command lines share
    "cli",
    "cli.commands",
    "cli.diagnose",
    "cli.name",
    "cli.parser",
)
STATESET_CLI = ("stateset.cli", "stateset.cli.commands", "stateset.cli.parser")
UIDRIVE_CLI = (
    "uidrive.cli",
    "uidrive.cli.commands",
    "uidrive.cli.parser",
)
UICRAWL_CLI = (
    "uicrawl.cli",
    "uicrawl.cli.commands",
    "uicrawl.cli.crawl_dry",
    "uicrawl.cli.crawl_press",
    "uicrawl.cli.parser",
    "uicrawl.cli.tree",
    "uicrawl.cli.tree_html",
    "uicrawl.cli.tree_texts",
)
ABOVE = (*UICRAWL, *UICRAWL_CLI, *CLI, *STATESET_CLI, *UIDRIVE_CLI)
LAYERS = {
    **dict.fromkeys(BASE, "base"),
    **dict.fromkeys(READ, "read"),
    **dict.fromkeys(SEND, "send"),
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
# The methods of the two sides of the paste route, each defined in its own
# mixin: stateset puts the text on the clipboard and clears it, the input side
# checks the field, presses the paste key and calls stateset for the rest.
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
READ_MIXINS = (_PinMixin, _ReadsMixin, _ForegroundMixin, _ScreenMixin)


def vars_of(cls: type, name: str) -> object:
    """Return the attribute `name` as stored in the class that defines it."""
    return next(vars(c)[name] for c in cls.__mro__ if name in vars(c))


def is_method_or_property(value: object) -> bool:
    return inspect.isfunction(value) or isinstance(value, property)


def module_name(path: Path) -> str:
    """Return the name of `path` in `LAYERS`.

    Below uiprobe ("device.pin", "" for the package), or starting with
    ``adbwire`` ("adbwire.pin", "adbwire" for the package) or ``adbguest``
    ("adbguest.clipjar"), ``stateset`` ("stateset.apps"), ``uidrive``
    ("uidrive.input") or ``uicrawl`` ("uicrawl.settings").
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
    """Return the importable name of the module `name` in `LAYERS`."""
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


def imported_modules(source: str, name: str, *, package: bool) -> set[str]:
    """Return every module of `LAYERS` that `source` (module `name`) imports.

    Names come back as in `LAYERS`: below uiprobe ("device.pin"), or starting
    with ``adbwire``, ``adbguest``, ``stateset``, ``uidrive`` or ``uicrawl``.
    """
    found: set[str] = set()
    for target in imported_names(source, name, package=package):
        if target == "uiprobe":
            found.add("")
        elif target.startswith("uiprobe."):
            found.add(target.removeprefix("uiprobe."))
        elif is_package_module(target):
            found.add(target)
    return found


def uiprobe_imports(source: str, name: str, *, package: bool) -> list[str]:
    """Return every import of uiprobe (or of a module in it) in `source`."""
    return sorted(
        target
        for target in imported_names(source, name, package=package)
        if target == "uiprobe" or target.startswith("uiprobe.")
    )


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
    return sorted(
        [
            *SOURCE_DIR.rglob("*.py"),
            *ADBWIRE_DIR.rglob("*.py"),
            *ADBGUEST_DIR.rglob("*.py"),
            *STATESET_DIR.rglob("*.py"),
            *UIDRIVE_DIR.rglob("*.py"),
            *UICRAWL_DIR.rglob("*.py"),
        ]
    )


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


def test_adbwire_imports_nothing_from_uiprobe() -> None:
    bad = {}
    for path in sorted(ADBWIRE_DIR.rglob("*.py")):
        name = module_name(path)
        found = uiprobe_imports(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_adbguest_imports_nothing_from_uiprobe() -> None:
    bad = {}
    for path in sorted(ADBGUEST_DIR.rglob("*.py")):
        name = module_name(path)
        found = uiprobe_imports(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_adbguest_imports_only_adbwire_and_the_standard_library() -> None:
    bad = {}
    for path in sorted(ADBGUEST_DIR.rglob("*.py")):
        name = module_name(path)
        found = sorted(
            target
            for target in imported_names(
                path.read_text(encoding="utf-8"),
                name,
                package=path.name == "__init__.py",
            )
            if target.split(".")[0] not in {"adbwire", "adbguest"}
            and target.split(".")[0] not in sys.stdlib_module_names
        )
        if found:
            bad[name] = found
    assert bad == {}


# The layers of uiprobe that stateset and uidrive may import from.
STATESET_UIPROBE_LAYERS = ("base", "read")
UIDRIVE_UIPROBE_LAYERS = ("base", "read")
# The packages of its own that each of the two may import.
STATESET_PACKAGES = frozenset({"adbwire", "adbguest", "stateset"})
UIDRIVE_PACKAGES = frozenset({"adbwire", "adbguest", "stateset", "uidrive"})


# The one module of uiprobe's above layer that the command lines of stateset
# and uidrive may import: the parts every command line shares.
SHARED_CLI = "uiprobe._clishared"


def is_cli_module(name: str) -> bool:
    """Whether `name` is a command line module of stateset or uidrive."""
    return name in STATESET_CLI or name in UIDRIVE_CLI


def restricted_problems(
    source: str,
    name: str,
    *,
    package: bool,
    packages: frozenset[str],
    layers: tuple[str, ...],
) -> list[str]:
    """Return the imports of `source` (module `name`) that the rule forbids.

    Allowed: the standard library, the packages in `packages` and the modules
    of uiprobe in `layers`; and for a command line module of the package
    (`is_cli_module`), `uiprobe._clishared` and its names too. Everything else
    is named: an above module of uiprobe, a package of its own that is not in
    `packages` and any other package.
    """
    bad = []
    for target in sorted(imported_names(source, name, package=package)):
        top = target.split(".")[0]
        if top in sys.stdlib_module_names or top in packages:
            continue
        if is_cli_module(name) and (
            target == SHARED_CLI or target.startswith(SHARED_CLI + ".")
        ):
            continue
        if top == "uiprobe":
            layer = layer_of(target.removeprefix("uiprobe.") if "." in target else "")
            if layer in layers:
                continue
            bad.append(f"{target} ({layer})")
        else:
            bad.append(target)
    return bad


def stateset_problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (module `name`) that stateset forbids.

    Allowed: the standard library, `adbwire`, `adbguest`, `stateset` itself and
    the modules of uiprobe in the base and read layers. Everything else is
    named, a send or above module of uiprobe, `uidrive` and any other package.
    """
    return restricted_problems(
        source,
        name,
        package=package,
        packages=STATESET_PACKAGES,
        layers=STATESET_UIPROBE_LAYERS,
    )


def uidrive_problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (module `name`) that uidrive forbids.

    Allowed: the standard library, `adbwire`, `adbguest`, `stateset`, `uidrive`
    itself and the modules of uiprobe in the base and read layers. Everything
    else is named, a send or above module of uiprobe and any other package.
    """
    return restricted_problems(
        source,
        name,
        package=package,
        packages=UIDRIVE_PACKAGES,
        layers=UIDRIVE_UIPROBE_LAYERS,
    )


def test_stateset_imports_only_what_the_rule_allows() -> None:
    bad = {}
    for path in sorted(STATESET_DIR.rglob("*.py")):
        name = module_name(path)
        found = stateset_problems(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_uidrive_imports_only_what_the_rule_allows() -> None:
    bad = {}
    for path in sorted(UIDRIVE_DIR.rglob("*.py")):
        name = module_name(path)
        found = uidrive_problems(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


# The modules outside uicrawl that may import it: none.
CLI_IMPORTING_UICRAWL: frozenset[str] = frozenset()


def uicrawl_imports(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of uicrawl in `source` (module `name`) that are not allowed.

    Nothing outside uicrawl may import it.
    """
    top = name.split(".")[0]
    if top == "uicrawl" or name in CLI_IMPORTING_UICRAWL:
        return []
    return sorted(
        target
        for target in imported_names(source, name, package=package)
        if target.split(".")[0] == "uicrawl"
    )


def test_uicrawl_is_imported_by_nothing_outside_it() -> None:
    bad = {}
    for path in sources():
        name = module_name(path)
        found = uicrawl_imports(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def uiprobe_problems(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of `source` (a module of uiprobe) that are not
    `adbwire`, uiprobe or the standard library."""
    return sorted(
        target
        for target in imported_names(source, name, package=package)
        if target.split(".")[0] not in {"adbwire", "uiprobe"}
        and target.split(".")[0] not in sys.stdlib_module_names
    )


# The modules of uiprobe that may import the other packages: none.
UIPROBE_IMPORTING_OTHERS: frozenset[str] = frozenset()


def test_uiprobe_imports_only_adbwire() -> None:
    bad = {}
    for path in sorted(SOURCE_DIR.rglob("*.py")):
        name = module_name(path)
        if name in UIPROBE_IMPORTING_OTHERS:
            continue
        found = uiprobe_problems(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def test_the_uiprobe_checker_catches_each_other_package() -> None:
    for source in (
        "import uidrive",
        "from stateset.apps import _AppsMixin",
        "from uicrawl import crawl_run",
        "def f():\n    import adbguest.clipjar",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uicrawl",
        "import requests",
    ):
        assert uiprobe_problems(source, "device.screen", package=False), source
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
    # then import uiprobe alone: no module of stateset, uidrive, uicrawl or
    # adbguest is loaded, so nothing that sends or crawls is.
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
    folder = SRC_DIR.joinpath(*parts)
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


def crawl_modules(source: str, name: str) -> list[str]:
    """Return the modules of `uicrawl` that `source` (module `name`) reaches."""
    return sorted(
        m for m in reached_modules(source, name) if m.split(".")[0] == "uicrawl"
    )


def test_the_diagnose_command_imports_no_crawl_module() -> None:
    # ``uiprobe diagnose`` reads the window list only: the window tests it
    # shares with the crawl are in the read layer, and nothing it imports
    # imports `uicrawl`.
    source = source_of("cli.diagnose").read_text(encoding="utf-8")
    assert crawl_modules(source, "cli.diagnose") == []
    reached = reached_modules(source, "cli.diagnose")
    assert "inputwindows" in reached
    # It takes only the program's name from the command line (`cli.name`).
    assert not reached & {"cli", "cli.commands", "cli.parser", "crawl_driver"}
    assert "cli.name" in reached


def test_the_crawl_module_checker_follows_every_import() -> None:
    for source in (
        "from uicrawl.crawl_driver import _app_window",
        "import uicrawl",
        "def f():\n    from uicrawl.crawl_preview import check_package",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uicrawl",
    ):
        assert crawl_modules(source, "cli.diagnose"), source
    for source in (
        # uiprobe's command line imports no crawl module, directly or not.
        "from uiprobe.cli.commands import _cmd_dump",
        "from uiprobe.cli.parser import _build_parser",
        "from uiprobe.cli import main",
        "from uiprobe.inputwindows import _app_window",
        "from adbwire.packagename import check_package",
        "from uiprobe._clishared import _emit",
        "from uiprobe.device import Device",
        "import uiprobe",
    ):
        assert not crawl_modules(source, "cli.diagnose"), source


def test_the_uicrawl_checker_catches_each_import_below_the_above_layer() -> None:
    for source in (
        "import uicrawl",
        "import uicrawl.settings",
        "from uicrawl import settings",
        "from uicrawl.settings import load_settings",
        "def f():\n    from uicrawl.guards import Policy",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uicrawl",
    ):
        for name in ("device.screen", "device.input", "model", "uidrive.keys"):
            assert uicrawl_imports(source, name, package=False), (source, name)
    # uicrawl itself may; no other module may, the command lines included.
    for name in ("uicrawl.runlog", "uicrawl.crawl", "uicrawl.cli.crawl_press"):
        assert not uicrawl_imports("import uicrawl.settings", name, package=False)
    for name in (
        "",
        "device",
        "model",
        "_clishared",
        "cli",
        "cli.commands",
        "stateset.apps",
        "stateset.cli",
        "uidrive.input",
        "uidrive.cli.commands",
    ):
        assert uicrawl_imports("import uicrawl.settings", name, package=False), name


def test_the_stateset_checker_catches_each_forbidden_import() -> None:
    for source in (
        "from uiprobe import crawl_run",
        "from uiprobe.crawl import Policy",
        "from uiprobe.cli import main",
        "from uiprobe.cli.commands import _cmd_dump",
        "from uiprobe._clishared import _emit",
        "def f():\n    from uiprobe.cli import main",
        "import requests",
        "import uidrive",
        "from uidrive.input import _InputMixin",
        "import uicrawl",
        "from uicrawl.settings import load_settings",
    ):
        assert stateset_problems(source, "stateset.apps", package=False), source
    for source in (
        "from adbwire.pin import _PinMixin",
        "from adbguest.clipjar import DEVICE_JAR",
        "from uiprobe.device import Device",
        "import uiprobe",
        "from uiprobe.device.screen import HOME_COMMAND",
        "from uiprobe.device.readstate import _ReadState",
        "from uiprobe.errors import LaunchFailedError",
        "import uiprobe.device.screen",
        "from stateset.state import _StateSetState",
        "from . import state",
        "import re",
    ):
        assert not stateset_problems(source, "stateset.apps", package=False), source


def test_the_uidrive_checker_catches_each_forbidden_import() -> None:
    for source in (
        "from uiprobe import crawl_run",
        "from uiprobe.crawl import Policy",
        "from uiprobe.cli import main",
        "from uiprobe.cli.parser import _build_parser",
        "from uiprobe._clishared import _emit",
        "def f():\n    from uiprobe.cli import main",
        "import requests",
        "import uicrawl",
        "from uicrawl.settings import load_settings",
        "def f():\n    from uicrawl import settings",
    ):
        assert uidrive_problems(source, "uidrive.input", package=False), source
    for source in (
        "from adbwire.pin import _PinMixin",
        "from adbguest.clipjar import DEVICE_JAR",
        "from stateset.clipboard import _ClipboardSetMixin",
        "from uiprobe.device import Device",
        "import uiprobe",
        "from uiprobe.device.screen import HOME_COMMAND",
        "from uiprobe.device.readstate import _ReadState",
        "from uiprobe.device.parse import _parse_display_size",
        "from uiprobe.errors import UiprobeError",
        "from uiprobe.model import Bounds",
        "import uiprobe.device.screen",
        "from uidrive.sendstate import _SendState",
        "from . import sendstate",
        "import re",
    ):
        assert not uidrive_problems(source, "uidrive.input", package=False), source


def test_stateset_and_uidrive_command_lines_import_only_the_shared_part() -> None:
    for name, checker in (
        ("stateset.cli.commands", stateset_problems),
        ("uidrive.cli.commands", uidrive_problems),
    ):
        for source in (
            "from uiprobe._clishared import _emit",
            "from uiprobe import _clishared",
            "import uiprobe._clishared",
        ):
            assert not checker(source, name, package=False), (name, source)
        for source in (
            "from uiprobe.cli import main",
            "from uiprobe.cli.commands import _cmd_dump",
            "import uicrawl",
            "from uicrawl.cli.parser import _press_only",
        ):
            assert checker(source, name, package=False), (name, source)
    # The allowance is the command line's only.
    for name, checker in (
        ("stateset.apps", stateset_problems),
        ("uidrive.input", uidrive_problems),
    ):
        assert checker("from uiprobe._clishared import _emit", name, package=False)


def test_stateset_modules_import_with_the_send_and_above_modules_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Load stateset afresh while every above module of uiprobe (its command
    # line) and every module of uidrive and uicrawl is blocked; uiprobe's
    # base and read modules and the already loaded `adbwire` and `adbguest`
    # stay.
    blocked = [
        full_name(n)
        for n, layer in LAYERS.items()
        if layer in {"send", "above"}
        if not is_package_module(n)
    ]
    for name in [n for n in sys.modules if n.split(".")[0] == "uicrawl"]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [n for n in sys.modules if n.split(".")[0] == "stateset"]:
        monkeypatch.delitem(sys.modules, name)
    for name in blocked:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [n for n in sys.modules if n.split(".")[0] == "uidrive"]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in sorted(n for n in LAYERS if n.startswith("stateset")):
        if is_cli_module(name):
            continue  # it imports `uiprobe._clishared`, see below
        importlib.import_module(name)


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
        ("uidrive.cli.commands", "from stateset.cli import main"),
        ("uidrive.cli", "import stateset.cli.commands"),
        ("stateset.cli.parser", "from uidrive.cli.parser import PROGRAM"),
        ("uicrawl.cli.crawl_dry", "from uidrive.cli import commands"),
        ("uicrawl.cli", "def f():\n    from uiprobe.cli import main"),
        ("cli.commands", "from uicrawl.cli.tree import x"),
        ("uidrive.input", "from uicrawl.cli import run"),
    ):
        assert other_cli_imports(source, name, package=False), (name, source)
    for name, source in (
        ("uidrive.cli.commands", "from uidrive.cli.parser import PROGRAM"),
        ("uidrive.cli.commands", "from uiprobe._clishared import _emit"),
        ("uicrawl.cli.crawl_dry", "from uidrive.configpath import _is_missing"),
        ("cli", "from uiprobe.cli.commands import _cmd_dump"),
        ("uicrawl.cli", "from . import tree"),
    ):
        assert not other_cli_imports(source, name, package=False), (name, source)


@pytest.mark.parametrize("package", sorted(TOOL_CLIS))
def test_the_command_lines_import_with_the_other_command_lines_blocked(
    package: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each tool's command line loads with the command line of every other
    # tool blocked, and with the packages it must not import at all blocked
    # (uicrawl for stateset and uidrive, uidrive for stateset): of the above
    # layer it needs only its own modules and `uiprobe._clishared`.
    own = TOOL_CLIS[package]
    banned = {"stateset": {"uidrive", "uicrawl"}, "uidrive": {"uicrawl"}}
    # Importing the command line afresh rebinds `cli` on its package; put the
    # loaded one back afterwards, with the entries of sys.modules.
    parent = importlib.import_module(package)
    monkeypatch.setattr(parent, "cli", importlib.import_module(own))
    for name in [n for n in sys.modules if n == own or n.startswith(own + ".")]:
        monkeypatch.delitem(sys.modules, name)
    for name in [
        n for n in sys.modules if n.split(".")[0] in banned.get(package, set())
    ]:
        monkeypatch.setitem(sys.modules, name, None)
    for tool, cli in TOOL_CLIS.items():
        if tool == package:
            continue
        blocked = [
            full_name(m)
            for m in LAYERS
            if full_name(m) == cli or full_name(m).startswith(cli + ".")
        ]
        assert cli in blocked
        for module in blocked:
            monkeypatch.setitem(sys.modules, module, None)
        # A loaded command line is also an attribute of its package
        # (`from stateset import cli`): take that away too for the test.
        loaded = sys.modules.get(tool)
        if loaded is not None:
            monkeypatch.delattr(loaded, "cli", raising=False)
    mine = [
        full_name(n)
        for n in LAYERS
        if full_name(n) == own or full_name(n).startswith(own + ".")
    ]
    assert len(mine) >= 3
    for name in sorted(mine):
        importlib.import_module(name)


def test_uidrive_modules_import_with_the_send_and_above_modules_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As for stateset: load uidrive afresh while every above module of
    # uiprobe and every module of uicrawl is blocked; uiprobe's base and read
    # modules and the already loaded `adbwire`, `adbguest` and `stateset` stay.
    blocked = [
        full_name(n)
        for n, layer in LAYERS.items()
        if layer in {"send", "above"}
        if not is_package_module(n)
    ]
    for name in [n for n in sys.modules if n.split(".")[0] == "uicrawl"]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [n for n in sys.modules if n.split(".")[0] == "uidrive"]:
        monkeypatch.delitem(sys.modules, name)
    for name in blocked:
        monkeypatch.setitem(sys.modules, name, None)
    for name in sorted(n for n in LAYERS if n.startswith("uidrive")):
        if is_cli_module(name):
            continue  # it imports `uiprobe._clishared`, see above
        importlib.import_module(name)


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("stateset")))
def test_each_stateset_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each module loads on its own, whatever comes first in a process: unload
    # every package (the originals come back when the test ends), then
    # import `name` first.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module(name)
    assert "uiprobe.device" in sys.modules


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("uidrive")))
def test_each_uidrive_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for stateset: unload every package, then import `name` first.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module(name)
    assert "uiprobe.device" in sys.modules


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("uicrawl")))
def test_each_uicrawl_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for stateset: unload every package, then import `name` first.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module(name)
    assert "uiprobe.device" in sys.modules


def test_the_checker_finds_each_kind_of_uiprobe_import() -> None:
    for source in (
        "import uiprobe",
        "import uiprobe.errors",
        "from uiprobe import errors",
        "from uiprobe.errors import UiprobeError",
        "from uiprobe.device.pin import REPIN_WAIT",
        "def f():\n    import uiprobe.model",
        "if TYPE_CHECKING:\n    from uiprobe.model import Screen",
    ):
        assert uiprobe_imports(source, "adbwire.pin", package=False), source
    for source in (
        "from adbwire.errors import UiprobeError",
        "from . import errors",
        "import os",
    ):
        assert not uiprobe_imports(source, "adbwire.pin", package=False), source
    # The same rule holds for the package's own __init__.
    assert uiprobe_imports("from uiprobe import x", "adbwire", package=True)
    # And for adbguest, whose modules may import adbwire.
    assert uiprobe_imports(
        "from uiprobe.errors import x", "adbguest.clipjar", package=False
    )
    assert uiprobe_imports("from uiprobe import x", "adbguest", package=True)
    assert not uiprobe_imports(
        "from adbwire.errors import UiprobeError", "adbguest.clipjar", package=False
    )


def test_adbwire_modules_import_without_uiprobe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Import every adbwire module afresh while uiprobe cannot be imported at
    # all (a None entry in sys.modules makes its import fail); the original
    # modules come back when the test ends.
    for name in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        if name.startswith("adbwire"):
            monkeypatch.delitem(sys.modules, name)
        else:
            monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "uiprobe", None)
    for name in sorted(n for n in LAYERS if n.startswith("adbwire")):
        importlib.import_module(name)
    # Only adbwire modules were loaded by that.
    assert not [m for m, v in sys.modules.items() if m.startswith("uiprobe") and v]


def test_adbguest_modules_import_without_uiprobe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As for adbwire: import every adbguest module afresh while uiprobe cannot
    # be imported at all. adbwire stays loaded, since adbguest may use it.
    for name in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        if name.split(".")[0] == "adbwire":
            continue
        if name.startswith("adbguest"):
            monkeypatch.delitem(sys.modules, name)
        else:
            monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setitem(sys.modules, "uiprobe", None)
    for name in sorted(n for n in LAYERS if n.startswith("adbguest")):
        importlib.import_module(name)
    assert not [m for m, v in sys.modules.items() if m.startswith("uiprobe") and v]


def test_the_checker_catches_each_kind_of_import() -> None:
    # A read module that reaches a later layer in each way an import can.
    cases = [
        "from uidrive.input import _InputMixin",
        "import stateset.vibrate",
        "from uidrive import clipboard",
        "from ..cli import commands",
        "from .. import _clishared",
        "def f():\n    from adbguest.clipjar import DEVICE_JAR",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from uidrive.sendstate import _SendState",
    ]
    for source in cases:
        assert violations(source, "device.screen", package=False), source
    assert violations("from uicrawl.crawl import Policy", "adbwire.pin", package=False)
    # A package's own __init__ is the package, by name or relatively: from a
    # base module, uiprobe (read) is a later layer.
    for source in (
        "from uiprobe.__init__ import Device",
        "from .__init__ import Device",
        "import uiprobe.device.__init__",
    ):
        assert violations(source, "errors", package=False), source
    # A submodule named in a from-import is itself a target.
    assert "uidrive.clipboard" in imported_modules(
        "from uidrive import clipboard", "device.screen", package=False
    )
    assert "device.focus" in imported_modules(
        "from . import focus", "device.screen", package=False
    )
    # Allowed directions.
    assert not violations(
        "from .focus import FocusedWindow", "device.screen", package=False
    )
    assert not violations(
        "from uiprobe.model import Screen", "uidrive.input", package=False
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


INPUT_METHODS = frozenset(
    {"key", "paste_text", "scroll", "scroll_display", "swipe", "tap", "type_text"}
)
STATE_METHODS = frozenset({"launch", "stop_app", "vibrate"})


@pytest.mark.parametrize(
    ("device", "mixins", "methods"),
    [
        (uidrive.Device, (_InputMixin, _ClipboardMixin), INPUT_METHODS),
        (stateset.Device, (_AppsMixin, _VibrateMixin), STATE_METHODS),
    ],
)
def test_each_tool_device_is_the_read_device_plus_its_mixins(
    device: type, mixins: tuple[type, ...], methods: frozenset[str]
) -> None:
    assert device.__bases__ == (_ReadDevice, *mixins)
    public = {name for name in dir(device) if not name.startswith("_")}
    assert public == READ_DEVICE_METHODS | methods
    for name in methods:
        owner = next(cls for cls in device.__mro__ if name in vars(cls))
        assert owner in mixins, name
        assert is_method_or_property(vars(owner)[name]), name
    for name in READ_DEVICE_METHODS:
        assert vars_of(device, name) is vars_of(_ReadDevice, name), name
    # stateset's Device has no clipboard method: the helper is uidrive's to use.
    assert issubclass(device, _ClipboardSetMixin) == (device is uidrive.Device)


def test_the_crawl_device_is_both_and_keeps_every_attribute() -> None:
    assert Device is uicrawl.Device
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


def own_methods(cls: type) -> set[str]:
    """Return the methods (static ones included) that `cls` itself defines."""
    return {
        name
        for name, value in vars(cls).items()
        if inspect.isfunction(value) or isinstance(value, staticmethod)
    }


def test_the_paste_route_is_split_between_stateset_and_the_input_side() -> None:
    assert _ClipboardMixin.__bases__ == (_SendState, _ClipboardSetMixin)
    assert own_methods(_ClipboardSetMixin) == CLIPBOARD_SET_METHODS
    assert own_methods(_ClipboardMixin) == PASTE_METHODS
    assert _ClipboardSetMixin.__module__ == "stateset.clipboard"
    assert _ClipboardMixin.__module__ == "uidrive.clipboard"
    for name in CLIPBOARD_SET_METHODS | PASTE_METHODS:
        owner = next(cls for cls in Device.__mro__ if name in vars(cls))
        assert owner in {_ClipboardMixin, _ClipboardSetMixin}, name


def test_device_type_hints_still_resolve() -> None:
    # The latest screen is typed only for the type checker, so the class has
    # no run-time annotation that could fail to resolve.
    assert typing.get_type_hints(Device) == {}
    for name in sorted(READ_DEVICE_METHODS | SEND_METHODS):
        value = vars_of(Device, name)
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)
    for cls in (_ReadDevice, uidrive.Device, stateset.Device):
        assert typing.get_type_hints(cls) == {}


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
