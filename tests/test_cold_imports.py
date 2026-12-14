"""Each entry point, imported first in a cold import, leaves the same modules
and names on `uiprobe` and its packages as on main at 2a45cfd.

`tests/data/cold_import_matrix.json` was generated from that commit: for each
entry point, the modules of `uiprobe` reachable as attributes (through the
attributes of the package and of its packages) and the non-dunder names of each
of those packages. `base` holds the names after ``import uiprobe``; an entry
lists a package again only when its names differ from `base`.

Names that this change adds to `uiprobe.cli` (the `uicrawl` program) are the
only ones allowed beyond the pinned sets.
"""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

import pytest

DATA = json.loads(
    (Path(__file__).parent / "data" / "cold_import_matrix.json").read_text()
)
ADDED = {"uiprobe.cli": {"_build_uicrawl_parser", "uicrawl_main"}}

PACKAGES = {"uiprobe", "adbwire", "adbguest", "stateset", "uidrive", "uicrawl"}


def reach(module: types.ModuleType, seen: dict[str, types.ModuleType]) -> None:
    """Collect the modules reachable from `module` through its attributes."""
    for key, value in list(vars(module).items()):
        if (
            isinstance(value, types.ModuleType)
            and value.__name__ == f"{module.__name__}.{key}"
            and value.__name__ not in seen
        ):
            seen[value.__name__] = value
            reach(value, seen)


@pytest.fixture
def unloaded(monkeypatch: pytest.MonkeyPatch):
    """Unload every package for the test; drop what the test imported after it.

    Modules that were not loaded before the test must not stay behind, or they
    would hold objects of the packages that were loaded afresh.
    """
    for name in [n for n in sys.modules if n.split(".")[0] in PACKAGES]:
        monkeypatch.delitem(sys.modules, name)
    yield
    for name in [n for n in sys.modules if n.split(".")[0] in PACKAGES]:
        del sys.modules[name]


def cold(entry: str) -> dict:
    """Import `entry` (every package is unloaded); return what is left of uiprobe."""
    importlib.import_module(entry)
    seen = {"uiprobe": sys.modules["uiprobe"]}
    reach(sys.modules["uiprobe"], seen)
    packages = {
        name: sorted(
            k for k in vars(m) if not (k.startswith("__") and k.endswith("__"))
        )
        for name, m in seen.items()
        if hasattr(m, "__path__")
    }
    return {"modules": sorted(seen), "packages": packages}


@pytest.mark.usefixtures("unloaded")
@pytest.mark.parametrize("entry", sorted(DATA["entries"]))
def test_the_entry_point_leaves_what_it_left_on_main(
    entry: str,
) -> None:
    expected = DATA["entries"][entry]
    got = cold(entry)
    assert got["modules"] == expected["modules"]
    for package, names in got["packages"].items():
        pinned = set(expected["packages"].get(package, DATA["base"].get(package, [])))
        assert set(names) - ADDED.get(package, set()) == pinned, package
    assert set(got["packages"]) == set(DATA["base"]) | set(expected["packages"])
