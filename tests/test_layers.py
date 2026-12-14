"""The layers of uiprobe and the direction of their imports.

Every module under src/uiprobe, src/adbwire, src/adbguest, src/stateset,
src/uidrive and src/uicrawl has a layer in `LAYERS`: base
(the adb transport and the pin, which is the whole `adbwire` package; the
modules of uiprobe in this layer only re-export from it, apart from
`errors`), read (reads the device and the screen), send (changes the device)
or above (the crawl, the CLI and the rest; the crawl is the `uicrawl` package,
and the modules of uiprobe that carried it re-export it for now). `adbguest`
(the helpers that uiprobe places on a device) is in the send layer: above
`adbwire`, and the send layer of uiprobe may import it. `stateset` (the app
start and stop, the vibration,
and putting text on the device clipboard and clearing it) is a package of its
own in the send layer too, and so is `uidrive` (taps, swipes, keys, typed text
and the paste key of the paste route). A module may import only modules
of its own layer or of a layer before it in that order. Every import counts:
at run time, inside a function, and for type checking only; relative imports
are resolved first. A module missing from the table fails, so a new module has
to pick a layer. Names in `LAYERS` are below uiprobe ("device.pin"), or start
with ``adbwire`` ("adbwire.pin"), ``adbguest`` ("adbguest.clipjar") or
``stateset`` ("stateset.apps"), ``uidrive`` ("uidrive.input") or ``uicrawl``
("uicrawl.settings").

`adbwire` must import nothing from uiprobe at all, whatever the layers say.
`adbguest` must import nothing from uiprobe either, and nothing but `adbwire`
and the standard library.
`stateset` may import `adbwire`, `adbguest`, the standard library and the base
and read layers of uiprobe (the read modules, and `errors`, the one base module
of uiprobe that is not a re-export); it must import no send module of uiprobe
(`device.input`, `device.gestures`, `device.keys`, `device.text`,
`device.clipboard`, `device.sendstate`) and nothing above; it must not import
`uidrive` either.
`uidrive` may import `adbwire`, `adbguest`, `stateset`, the standard library and
the base and read layers of uiprobe, and it must import no send module of
uiprobe (the old paths of its own modules included) and nothing above.
`uicrawl` may import every other package. Nothing may import `uicrawl` except
the modules of uiprobe in the above layer (`uiprobe`, `uiprobe.device`, the
command line and the old paths that re-export it); every module that is not
above, and every other package, imports nothing of it.
The command line of ``uiprobe diagnose`` (`cli.diagnose`) reaches no module
of `uicrawl` through its imports, nor through theirs (the package `uiprobe`
itself, which still imports the crawl's names, is not followed).

`_ReadDevice` is built from the pin and the read mixins only, and `Device` is
`_ReadDevice` plus the send mixins. The paste route is split between the two
sides: stateset's clipboard mixin holds the helper (its push, its run, the
text on the clipboard, the clear and the clean-up), and uidrive's clipboard
mixin (the input side) is built on it and holds the checks of the field, the
paste key and the check of the result.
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
from uidrive.clipboard import _ClipboardMixin
from uidrive.input import _InputMixin
from uidrive.sendstate import _SendState
from uiprobe.device import Device
from uiprobe.device.foreground import _ForegroundMixin
from uiprobe.device.readdevice import _ReadDevice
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
    "_json",
    "adb",
    "device.failure",
    "device.pin",
    "device.select",
    "device.state",
    "errors",
    "packagename",
)
READ = (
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
    "stateset.launch",
    "stateset.state",
    "stateset.vibrate",
)
UIDRIVE = (
    "uidrive",  # the package itself
    "uidrive.clipboard",
    "uidrive.gestures",
    "uidrive.input",
    "uidrive.keyrules",
    "uidrive.keys",
    "uidrive.sendstate",
    "uidrive.text",
)
SEND = (
    *ADBGUEST,
    *STATESET,
    *UIDRIVE,
    "clipjar",  # re-exports adbguest.clipjar
    "device.apps",  # re-exports stateset.apps
    "device.clipboard",  # re-exports uidrive.clipboard
    "device.gestures",  # re-exports uidrive.gestures
    "device.input",  # re-exports uidrive.input
    "device.keys",  # re-exports uidrive.keys
    "device.launch",  # re-exports stateset.launch
    "device.sendstate",  # re-exports uidrive.sendstate
    "device.text",  # re-exports uidrive.text
    "device.vibrate",  # re-exports stateset.vibrate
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
# The modules of uiprobe below, from "also_target" on, only re-export the
# module of the same name in uicrawl (and `cli` and the package itself import it).
ABOVE = (
    *UICRAWL,
    "",  # the package itself
    "_clishared",  # the parts that the command lines share
    "also_target",
    "cli",
    "cli.commands",
    "cli.crawl_dry",
    "cli.crawl_press",
    "cli.diagnose",
    "cli.output",
    "cli.parser",
    "cli.tree",
    "cli.tree_html",
    "cli.tree_texts",
    "crawl",
    "crawl.actions",
    "crawl.engine",
    "crawl.prints",
    "crawl.rowpart",
    "crawl_driver",
    "crawl_driver.constants",
    "crawl_driver.driver",
    "crawl_driver.gate",
    "crawl_driver.helpers",
    "crawl_driver.loop",
    "crawl_driver.observe",
    "crawl_driver.person",
    "crawl_driver.run",
    "crawl_driver.send",
    "crawl_driver.state",
    "crawl_preview",
    "crawl_tree",
    "desktop",
    "device",
    "guards",
    "guards.constants",
    "guards.judge",
    "guards.matching",
    "guards.policy",
    "guards.scroll",
    "guards.switchrows",
    "guards.tree",
    "guards.words",
    "htmlfile",
    "runlog",
    "settings",
)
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
    of uiprobe in `layers`. Everything else is named: a send or above module
    of uiprobe (the package `uiprobe` itself and `uiprobe.device` included,
    which are above), a package of its own that is not in `packages` and any
    other package.
    """
    bad = []
    for target in sorted(imported_names(source, name, package=package)):
        top = target.split(".")[0]
        if top in sys.stdlib_module_names or top in packages:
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


def uicrawl_imports(source: str, name: str, *, package: bool) -> list[str]:
    """Return the imports of uicrawl in `source` (module `name`) that are not allowed.

    Only the modules of uiprobe in the above layer may import uicrawl (and
    uicrawl itself, of course).
    """
    top = name.split(".")[0]
    if top == "uicrawl" or (not is_package_module(name) and LAYERS[name] == "above"):
        return []
    return sorted(
        target
        for target in imported_names(source, name, package=package)
        if target.split(".")[0] == "uicrawl"
    )


def test_uicrawl_is_imported_only_by_the_above_modules_of_uiprobe() -> None:
    bad = {}
    for path in sources():
        name = module_name(path)
        found = uicrawl_imports(
            path.read_text(encoding="utf-8"), name, package=path.name == "__init__.py"
        )
        if found:
            bad[name] = found
    assert bad == {}


def source_of(name: str) -> Path:
    """Return the file of the module `name` in `LAYERS`."""
    parts = full_name(name).split(".")
    folder = SRC_DIR.joinpath(*parts)
    return folder / "__init__.py" if folder.is_dir() else folder.with_suffix(".py")


def reached_modules(source: str, name: str) -> set[str]:
    """Return every module of `LAYERS` that `source` (module `name`) imports,
    directly or through the modules it imports, and so on.

    The package `uiprobe` itself is not followed: every module of uiprobe
    runs it first, and it still imports the crawl's names (a later change
    takes them out). A name imported from a module counts as that module.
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
    # imports `uicrawl` (or an old path of uiprobe that re-exports it).
    source = source_of("cli.diagnose").read_text(encoding="utf-8")
    assert crawl_modules(source, "cli.diagnose") == []
    reached = reached_modules(source, "cli.diagnose")
    assert "inputwindows" in reached
    assert not reached & {"cli", "cli.commands", "cli.parser", "crawl_driver"}


def test_the_crawl_module_checker_follows_every_import() -> None:
    for source in (
        "from uicrawl.crawl_driver import _app_window",
        "import uicrawl",
        "def f():\n    from uicrawl.crawl_preview import check_package",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import uicrawl",
        # Old paths of uiprobe that re-export uicrawl, and modules that
        # import it in turn.
        "from uiprobe.crawl_driver import _app_window",
        "from uiprobe.crawl_preview import check_package",
        "from uiprobe.cli.commands import _single_serial",
        "from uiprobe.cli.parser import _UsageError",
    ):
        assert crawl_modules(source, "cli.diagnose"), source
    for source in (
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
    # The above modules of uiprobe, and uicrawl itself, may.
    for name in ("", "device", "cli.commands", "settings", "crawl", "uicrawl.runlog"):
        assert not uicrawl_imports("import uicrawl.settings", name, package=False)


def test_the_stateset_checker_catches_each_forbidden_import() -> None:
    for source in (
        "from uiprobe.device.input import _InputMixin",
        "import uiprobe.device.keys",
        "from uiprobe.device import gestures",
        "from uiprobe.device.text import x",
        "from uiprobe.device.clipboard import PasteResult",
        "from uiprobe.device.sendstate import _SendState",
        "from uiprobe.device import Device",
        "import uiprobe",
        "from uiprobe import crawl_run",
        "from uiprobe.crawl import Policy",
        "from uiprobe.cli import main",
        "def f():\n    from uiprobe.device.input import x",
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
        "from uiprobe.device.input import _InputMixin",
        "import uiprobe.device.keys",
        "from uiprobe.device import gestures",
        "from uiprobe.device.text import x",
        "from uiprobe.device.clipboard import PasteResult",
        "from uiprobe.device.sendstate import _SendState",
        "from uiprobe.device.apps import _AppsMixin",
        "from uiprobe.device import Device",
        "import uiprobe",
        "from uiprobe import crawl_run",
        "from uiprobe.crawl import Policy",
        "from uiprobe.cli import main",
        "def f():\n    from uiprobe.device.input import x",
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
        "from uiprobe.device.screen import HOME_COMMAND",
        "from uiprobe.device.readstate import _ReadState",
        "from uiprobe.device.parse import _parse_display_size",
        "from uiprobe.errors import InputFailedError",
        "from uiprobe.model import Bounds",
        "import uiprobe.device.screen",
        "from uidrive.sendstate import _SendState",
        "from . import sendstate",
        "import re",
    ):
        assert not uidrive_problems(source, "uidrive.input", package=False), source


def test_stateset_modules_import_with_the_send_and_above_modules_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # uiprobe itself cannot be blocked: importing any module of it runs the
    # package, which imports `Device` and so every send module. So load stateset
    # afresh while every send and above module of uiprobe (but the package and
    # `uiprobe.device`, parents of the read modules) is blocked; the read
    # modules and the already loaded `adbwire` and `adbguest` stay.
    blocked = [
        full_name(n)
        for n, layer in LAYERS.items()
        if layer in {"send", "above"} and n not in {"", "device"}
        if not is_package_module(n)
    ]
    for name in [n for n in sys.modules if n.split(".")[0] == "stateset"]:
        monkeypatch.delitem(sys.modules, name)
    for name in blocked:
        monkeypatch.setitem(sys.modules, name, None)
    for name in [n for n in sys.modules if n.split(".")[0] == "uidrive"]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in sorted(n for n in LAYERS if n.startswith("stateset")):
        importlib.import_module(name)


def test_uidrive_modules_import_with_the_send_and_above_modules_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # As for stateset: load uidrive afresh while every send and above module
    # of uiprobe (but the package and `uiprobe.device`, parents of the read
    # modules) is blocked; the read modules and the already loaded `adbwire`,
    # `adbguest` and `stateset` stay.
    blocked = [
        full_name(n)
        for n, layer in LAYERS.items()
        if layer in {"send", "above"} and n not in {"", "device"}
        if not is_package_module(n)
    ]
    for name in [n for n in sys.modules if n.split(".")[0] == "uidrive"]:
        monkeypatch.delitem(sys.modules, name)
    for name in blocked:
        monkeypatch.setitem(sys.modules, name, None)
    for name in sorted(n for n in LAYERS if n.startswith("uidrive")):
        importlib.import_module(name)


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("stateset")))
def test_each_stateset_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # uiprobe imports stateset and stateset imports uiprobe's read modules, so
    # the module that comes first in a process decides whether the two packages
    # wait for each other half-loaded. Unload both (the originals come back
    # when the test ends), then import `name` first.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module(name)
    assert "uiprobe.device" in sys.modules


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("uidrive")))
def test_each_uidrive_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for stateset: uiprobe imports uidrive and uidrive imports uiprobe's
    # read modules, so the module that comes first in a process decides
    # whether the two packages wait for each other half-loaded. Unload both
    # (and stateset, which uiprobe imports too), then import `name` first.
    for loaded in [n for n in sys.modules if n.split(".")[0] in EVERY_PACKAGE]:
        monkeypatch.delitem(sys.modules, loaded)
    importlib.import_module(name)
    assert "uiprobe.device" in sys.modules


@pytest.mark.parametrize("name", sorted(n for n in LAYERS if n.startswith("uicrawl")))
def test_each_uicrawl_module_can_be_imported_first(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As for uidrive: uiprobe imports uicrawl (for `crawl_run` and the names
    # that moved) and uicrawl imports uiprobe, so the module that comes first
    # in a process decides whether the two packages wait for each other
    # half-loaded. Unload every package (the originals come back when the test
    # ends), then import `name` first.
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
    # A read module that reaches the send layer in each way an import can.
    cases = [
        "from uiprobe.device.input import _InputMixin",
        "import uiprobe.device.vibrate",
        "from uiprobe.device import clipboard",
        "from .apps import _AppsMixin",
        "from . import keys",
        "def f():\n    from adbguest.clipjar import DEVICE_JAR",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from uiprobe.device.sendstate import _SendState",
    ]
    for source in cases:
        assert violations(source, "device.screen", package=False), source
    assert violations("from uiprobe.crawl import Policy", "device.pin", package=False)
    # The package's own __init__ is the package (above), by name or relatively.
    for source in (
        "from uiprobe.__init__ import Device",
        "from ..__init__ import Device",
        "import uiprobe.device.__init__",
    ):
        assert violations(source, "device.screen", package=False), source
    # A submodule named in a from-import is itself a target.
    assert "device.clipboard" in imported_modules(
        "from uiprobe.device import clipboard", "device.screen", package=False
    )
    assert "device.keys" in imported_modules(
        "from . import keys", "device.screen", package=False
    )
    # Allowed directions.
    assert not violations(
        "from .state import _DeviceState", "device.screen", package=False
    )
    assert not violations(
        "from uiprobe.model import Screen", "device.input", package=False
    )


def test_read_device_is_built_from_the_pin_and_the_read_mixins() -> None:
    names = [cls.__name__ for cls in _ReadDevice.__mro__]
    assert names == [
        "_ReadDevice",
        "_PinMixin",
        "_ReadsMixin",
        "_ForegroundMixin",
        "_ScreenMixin",
        "_ReadState",
        "_DeviceState",
        "object",
    ]
    assert _ReadDevice.__bases__ == READ_MIXINS
    public = {name for name in dir(_ReadDevice) if not name.startswith("_")}
    assert public == READ_DEVICE_METHODS
    for name in READ_DEVICE_METHODS:
        owner = next(cls for cls in _ReadDevice.__mro__ if name in vars(cls))
        assert owner in READ_MIXINS, name
        assert is_method_or_property(vars(owner)[name]), name


def test_device_is_the_read_device_plus_the_send_mixins() -> None:
    assert Device.__bases__ == (_ReadDevice, *SEND_MIXINS)
    public = {name for name in dir(Device) if not name.startswith("_")}
    assert public == READ_DEVICE_METHODS | SEND_METHODS
    for name in SEND_METHODS:
        owner = next(cls for cls in Device.__mro__ if name in vars(cls))
        assert owner in SEND_MIXINS, name
        assert is_method_or_property(vars(owner)[name]), name
    for name in READ_DEVICE_METHODS:
        assert vars_of(Device, name) is vars_of(_ReadDevice, name), name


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
    # `info` names a type imported only for the type checker; its hints did
    # not resolve before the layers either.
    for name in sorted((READ_DEVICE_METHODS | SEND_METHODS) - {"info"}):
        value = vars_of(Device, name)
        function = value.fget if isinstance(value, property) else value
        typing.get_type_hints(function)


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
