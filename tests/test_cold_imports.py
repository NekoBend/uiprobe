"""Each entry point, imported first in a cold import, leaves the same modules
and names on `uiprobe` and its packages as on main at 2a45cfd.

`tests/data/cold_import_matrix.json` was generated from that commit: for each
entry point, the modules of `uiprobe` reachable as attributes (through the
attributes of the package and of its packages) and the non-dunder names of each
of those packages. `base` holds the names after ``import uiprobe``; an entry
lists a package again only when its names differ from `base`.

Names that were added to `uiprobe.cli` later are the only ones allowed beyond
the pinned sets: the `uicrawl` program, and the hooks that run each program
through `uiprobe._clishared`, the private module of the parts the command
lines share. That module is the only module allowed beyond the pinned ones,
and only where `uiprobe.cli` is loaded (it is then the one name added to
`uiprobe`). The device listings that read ``UIPROBE_ADB`` before
``ADBWIRE_ADB`` came later too: the module `uiprobe.device.listing`, and its
name and ``UIPROBE_ADB`` on `uiprobe.device`, wherever that is loaded.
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
ADDED = {
    "uiprobe.cli": {
        "_build_uicrawl_parser",
        "uicrawl_main",
        # The program hooks and the shared parts they run through.
        "_Program",
        "_main_program",
        "_parse_args",
        "_program",
        "_report_failure",
        "_run_program",
        "_type_words",
        "_uiprobe_words",
        "_usage_details",
    },
    "uiprobe": {"_clishared"},
}
ADDED_EVERYWHERE = {"uiprobe.device": {"UIPROBE_ADB", "listing"}}
ADDED_MODULES = {"uiprobe._clishared"}
ADDED_EVERYWHERE_MODULES = {"uiprobe.device.listing"}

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
    with_cli = "uiprobe.cli" in got["modules"]
    added = (ADDED_MODULES if with_cli else set()) | ADDED_EVERYWHERE_MODULES
    assert [m for m in got["modules"] if m not in added] == expected["modules"]
    assert added <= set(got["modules"])
    for package, names in got["packages"].items():
        pinned = set(expected["packages"].get(package, DATA["base"].get(package, [])))
        # `_clishared` is a name of `uiprobe` only once the module is loaded.
        allowed = (
            ADDED.get(package, set()) if package != "uiprobe" or with_cli else set()
        ) | ADDED_EVERYWHERE.get(package, set())
        assert set(names) - allowed == pinned, package
    assert set(got["packages"]) == set(DATA["base"]) | set(expected["packages"])
