"""adbguest imports only the standard library and adbwire, never a program above it."""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

import adbguest

PACKAGE_DIR = Path(adbguest.__file__).parent
ALLOWED = frozenset({"adbwire", "adbguest"})
BLOCKED = ("uiprobe", "stateset", "uidrive", "uicrawl")
DYNAMIC_MODULES = frozenset({"importlib", "runpy", "pkgutil"})
DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "import_module"})


def module_name(path: Path) -> str:
    """The dotted name of the module in `path`, which lies under the package."""
    parts = path.relative_to(PACKAGE_DIR.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def package_modules() -> dict[str, Path]:
    """Every module of the package, found by walking its folder."""
    return {module_name(path): path for path in sorted(PACKAGE_DIR.rglob("*.py"))}


def imported_names(source: str, module: str, *, package: bool) -> set[str]:
    """Every absolute module name that `source` (the module `module`) imports.

    Imports count wherever they stand in the file. Relative imports are
    resolved against `module`; one that leaves the top-level package is
    reported as written. ``from a import b`` counts both ``a`` and ``a.b``,
    since ``b`` may be a module.
    """
    anchor = module if package else module.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                written = "." * node.level + base
                try:
                    base = importlib.util.resolve_name(written, anchor)
                except ImportError:
                    found.add(written)
                    continue
            found.update([base, *(f"{base}.{alias.name}" for alias in node.names)])
    return found


def dynamic_uses(source: str) -> set[str]:
    """The names in `source` through which code can be imported or run without an
    import statement: `__import__`, `exec`, `eval` and `import_module`, as a
    name, as an attribute of anything, or imported (under another name too)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id in DYNAMIC_NAMES:
            found.add(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in DYNAMIC_NAMES:
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            found.update({alias.name for alias in node.names} & DYNAMIC_NAMES)
    return found


def forbidden_in(source: str, module: str, *, package: bool = False) -> list[str]:
    """What `source` must not have: an import of anything but the standard
    library, adbwire and adbguest; an import of importlib, runpy or pkgutil; and
    a use of `__import__`, `exec`, `eval` or `import_module`."""
    imports = imported_names(source, module, package=package)
    return sorted(
        {
            name
            for name in imports
            if name.split(".")[0] not in ALLOWED | sys.stdlib_module_names
        }
        | {name for name in imports if name.split(".")[0] in DYNAMIC_MODULES}
        | dynamic_uses(source)
    )


def test_the_walk_finds_the_package_modules() -> None:
    modules = package_modules()
    assert "adbguest" in modules
    assert "adbguest.clipjar" in modules
    assert modules["adbguest.clipjar"].name == "clipjar.py"


def test_every_module_imports_only_the_standard_library_and_adbwire() -> None:
    bad = {
        name: found
        for name, path in package_modules().items()
        if (
            found := forbidden_in(
                path.read_text(encoding="utf-8"),
                name,
                package=path.name == "__init__.py",
            )
        )
    }
    assert bad == {}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import uiprobe", ["uiprobe"]),
        ("import os, stateset", ["stateset"]),
        ("import uidrive.input as input_", ["uidrive.input"]),
        ("from uiprobe import errors", ["uiprobe", "uiprobe.errors"]),
        ("from uicrawl.walk import step", ["uicrawl.walk", "uicrawl.walk.step"]),
        ("def f():\n    import uiprobe\n", ["uiprobe"]),
        (
            "def f():\n    from stateset.apps import x\n",
            ["stateset.apps", "stateset.apps.x"],
        ),
        ("try:\n    import uidrive\nexcept ImportError:\n    pass\n", ["uidrive"]),
        ("class C:\n    from uiprobe.x import y\n", ["uiprobe.x", "uiprobe.x.y"]),
        ("import adbwirex", ["adbwirex"]),
        ("import adbguest_extra.part", ["adbguest_extra.part"]),
        ("from .. import uiprobe", [".."]),
        ("from ..uiprobe import x", ["..uiprobe"]),
        ("__import__('uiprobe')", ["__import__"]),
        ("def f():\n    return __import__('uiprobe')\n", ["__import__"]),
        ("import builtins\nbuiltins.__import__('x')", ["__import__"]),
        (
            "from builtins import __import__ as load\nload('uiprobe')",
            ["__import__"],
        ),
        ("import builtins\nbuiltins.eval('1')", ["eval"]),
        (
            "import sys\nsys.modules['importlib'].import_module('uiprobe')",
            ["import_module"],
        ),
        ("exec('import uiprobe')", ["exec"]),
        ("def f(s):\n    return eval(s)\n", ["eval"]),
        ("import importlib", ["importlib"]),
        (
            "from importlib import import_module",
            ["import_module", "importlib", "importlib.import_module"],
        ),
        ("def f():\n    import importlib.util\n", ["importlib.util"]),
        ("import runpy", ["runpy"]),
        ("from pkgutil import iter_modules", ["pkgutil", "pkgutil.iter_modules"]),
    ],
)
def test_the_checker_catches_a_forbidden_import_in_each_form(
    source: str, expected: list[str]
) -> None:
    assert forbidden_in(source, "adbguest.clipjar") == expected


@pytest.mark.parametrize(
    "source",
    [
        "from __future__ import annotations",
        "import os, hashlib\nfrom dataclasses import dataclass\nimport os.path",
        "import adbwire\nfrom adbwire.adb import AdbClient",
        "import adbguest.clipjar\nfrom adbguest import clipjar",
        "from . import clipjar",
        "from .clipjar import DEVICE_JAR",
        "def f():\n    from . import clipjar\n",
        "import os\nname = 'exec'\ntext = 'import importlib; __import__(x)'\n"
        "def evaluate(executor):\n    return executor.run(os.sep)\n",
    ],
)
def test_the_checker_accepts_the_allowed_imports(source: str) -> None:
    assert forbidden_in(source, "adbguest.other") == []


def test_the_checker_resolves_relative_imports_from_a_package_and_a_module() -> None:
    assert imported_names("from . import x", "adbguest.sub", package=True) == {
        "adbguest.sub",
        "adbguest.sub.x",
    }
    assert imported_names("from . import x", "adbguest.sub", package=False) == {
        "adbguest",
        "adbguest.x",
    }
    assert imported_names("from .. import x", "adbguest.sub.m", package=False) == {
        "adbguest",
        "adbguest.x",
    }


def test_every_module_imports_afresh_without_the_programs_above_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded = {
        name: module
        for name, module in sys.modules.items()
        if name.split(".")[0] == "adbguest"
    }
    for name in recorded:
        del sys.modules[name]
    try:
        for name in list(sys.modules):
            if name.split(".")[0] in BLOCKED:
                monkeypatch.setitem(sys.modules, name, None)
        for name in BLOCKED:
            monkeypatch.setitem(sys.modules, name, None)
            with pytest.raises(ImportError):
                importlib.import_module(name)

        for name in sorted(package_modules()):
            fresh = importlib.import_module(name)
            assert fresh not in recorded.values()
        assert not [
            name
            for name, module in sys.modules.items()
            if name.split(".")[0] in BLOCKED and module is not None
        ]
    finally:
        for name in [n for n in sys.modules if n.split(".")[0] == "adbguest"]:
            del sys.modules[name]
        sys.modules.update(recorded)
