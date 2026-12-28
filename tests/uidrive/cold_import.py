"""Import the packages in a cold state, and restore their `sys.modules` entries."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator
    from types import ModuleType

PACKAGES = frozenset(
    {"adbwire", "adbguest", "stateset", "uidrive", "uicrawl", "uiprobe"}
)


def _entries() -> list[str]:
    return [name for name in sys.modules if name.split(".")[0] in PACKAGES]


@contextmanager
def cold_modules() -> Generator[None]:
    """Unload every module of the six packages; afterwards put the original back.

    On the way out every entry of the six packages that is there then (modules
    imported inside, and the ``None`` entries that block a module) is removed,
    and the entries of before are restored, the very module objects.
    """
    snapshot: dict[str, ModuleType] = {name: sys.modules[name] for name in _entries()}
    for name in snapshot:
        del sys.modules[name]
    try:
        yield
    finally:
        for name in _entries():
            del sys.modules[name]
        sys.modules.update(snapshot)
