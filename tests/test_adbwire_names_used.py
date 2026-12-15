"""Every adbwire name the other packages use is on adbwire's promised list.

adbwire keeps the list of the names that the tools built on it import
(`PROMISED` in tests/adbwire/test_promised_names.py) and checks that each one
exists. This test reads the source of the other five packages and every test
outside tests/adbwire with ast, and checks that each adbwire name they use is
on that list, and each one their source uses is on its list of the source's
names (`SOURCE`). A name counts when it is

* imported: ``from adbwire.M import N`` gives ``adbwire.M.N`` (the module
  itself when N is one), ``import adbwire.M`` (also with ``as``) and ``from
  adbwire import M`` give the module ``adbwire.M``;
* reached through a module bound that way: ``M.N`` read, written or deleted,
  and ``setattr``, ``getattr``, ``delattr`` and ``monkeypatch.setattr`` or
  ``monkeypatch.delattr`` with the module and a literal name.

Not seen: names reached through a string (``importlib``, code run in a
subprocess) and the members of a class (``_PinMixin._shell_text``).
"""

from __future__ import annotations

import ast
from pathlib import Path

import adbwire
from tests.adbwire.test_promised_names import PROMISED, SOURCE

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
ADBWIRE = Path(adbwire.__file__).parent
# The packages built on adbwire.
USERS = ("adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")
_ATTRIBUTE_CALLS = frozenset({"setattr", "getattr", "delattr"})


def adbwire_modules() -> frozenset[str]:
    """The dotted names of adbwire and of each of its modules."""
    modules = {"adbwire"}
    for path in ADBWIRE.rglob("*.py"):
        parts = path.relative_to(ADBWIRE.parent).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        modules.add(".".join(parts))
    return frozenset(modules)


def _dotted(node: ast.expr) -> list[str] | None:
    """``a.b.c`` as ``["a", "b", "c"]``; None when it does not start at a name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


class _Reader:
    """The adbwire names one file uses."""

    def __init__(self, modules: frozenset[str]) -> None:
        self.modules = modules
        self.bound: dict[str, str] = {}  # local name -> adbwire module
        self.names: set[str] = set()

    def name_of(self, parts: list[str]) -> str | None:
        """The adbwire name a dotted path stands for: the longest module it
        starts with, plus the next part when there is one."""
        if parts[0] not in self.bound:
            return None
        full = [*self.bound[parts[0]].split("."), *parts[1:]]
        for end in range(len(full), 0, -1):
            module = ".".join(full[:end])
            if module in self.modules:
                return ".".join(full[: end + 1])
        return None

    def bind(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] != "adbwire":
                        continue
                    self.names.add(alias.name)
                    if alias.asname:
                        self.bound[alias.asname] = alias.name
                    else:
                        self.bound["adbwire"] = "adbwire"
            elif (
                isinstance(node, ast.ImportFrom)
                and not node.level
                and node.module is not None
                and node.module.split(".")[0] == "adbwire"
            ):
                for alias in node.names:
                    name = f"{node.module}.{alias.name}"
                    self.names.add(name)
                    if name in self.modules:
                        self.bound[alias.asname or alias.name] = name

    def read(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                parts = _dotted(node)
                if parts is not None and (name := self.name_of(parts)) is not None:
                    self.names.add(name)
            elif isinstance(node, ast.Call) and len(node.args) >= 2:
                function = node.func
                called = (
                    function.id
                    if isinstance(function, ast.Name)
                    else function.attr
                    if isinstance(function, ast.Attribute)
                    else None
                )
                target, attribute = node.args[0], node.args[1]
                if (
                    called in _ATTRIBUTE_CALLS
                    and isinstance(attribute, ast.Constant)
                    and isinstance(attribute.value, str)
                    and (parts := _dotted(target)) is not None
                    and (module := self.name_of(parts)) in self.modules
                ):
                    self.names.add(f"{module}.{attribute.value}")


def names_used(files: list[Path]) -> dict[str, set[str]]:
    """Each adbwire name the files use, with the files that use it."""
    modules = adbwire_modules()
    used: dict[str, set[str]] = {}
    for path in sorted(files):
        reader = _Reader(modules)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        reader.bind(tree)
        reader.read(tree)
        for name in reader.names:
            used.setdefault(name, set()).add(path.relative_to(ROOT).as_posix())
    return used


def users_files() -> list[Path]:
    """The source of the packages on adbwire and every test outside tests/adbwire."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    tests = ROOT / "tests"
    files += [
        path
        for path in tests.rglob("*.py")
        if not path.is_relative_to(tests / "adbwire")
    ]
    return files


def test_every_adbwire_name_used_is_promised() -> None:
    used = names_used(users_files())
    missing = {
        name: sorted(files) for name, files in used.items() if name not in PROMISED
    }
    assert missing == {}
    # A name the tools' source uses is on the list of the source's names.
    in_source = {
        name: sorted(files)
        for name, files in used.items()
        if name not in SOURCE and any(file.startswith("src/") for file in files)
    }
    assert in_source == {}


def test_the_reader_sees_each_form() -> None:
    source = """
import adbwire
import adbwire.pin
import adbwire.errors as errors
from adbwire import adb as adb_module, select
from adbwire.pin import _PinMixin, _SCRIPT_START
from adbwire._json import dumps

adbwire.pin._FIXED_FLOOR
errors.AdbError
adb_module.DEFAULT_SERVER = None
select.IDENTITY_COMMAND.split
monkeypatch.setattr(adb_module, "START_RETRY_SECONDS", 0.1)
getattr(adbwire.state, "_DeviceState")
hasattr(adbwire.errors, "NOT_A_PROMISE")
adbwire.__version__
"""
    reader = _Reader(adbwire_modules())
    tree = ast.parse(source)
    reader.bind(tree)
    reader.read(tree)
    assert reader.names == {
        "adbwire",
        "adbwire.__version__",
        "adbwire._json.dumps",
        "adbwire.adb",
        "adbwire.adb.DEFAULT_SERVER",
        "adbwire.adb.START_RETRY_SECONDS",
        "adbwire.errors",
        "adbwire.errors.AdbError",
        "adbwire.pin",
        "adbwire.pin._FIXED_FLOOR",
        "adbwire.pin._PinMixin",
        "adbwire.pin._SCRIPT_START",
        "adbwire.select",
        "adbwire.select.IDENTITY_COMMAND",
        "adbwire.state",
        "adbwire.state._DeviceState",
    }
