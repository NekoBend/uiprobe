"""The part of the settings file that the ``key`` command uses: ``[keys]``.

The settings reader and its validation of the whole file stay in
`uicrawl.settings`, and the ``key`` command still reads the file through it.
Only the key rules that are independent of the rest of the file moved here, to
the sending side: the key names a file may list, the keys and prefixes a file
receives from a later defaults version, the table's allowed names, the
warnings for ``remove`` and the fixed keys that are always refused.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from uidrive.keys import (
    DEVICE_WIDE_KEY_PREFIXES,
    DEVICE_WIDE_KEYS,
    FIXED_DEVICE_KEYS,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

# The defaults version (of the settings file) that added each key or prefix
# the built-in lists hold; one that is not named here is version 1.
LATER_KEYS: Final[dict[str, int]] = {}
LATER_PREFIXES: Final[dict[str, int]] = {}

# The built-in lists with the defaults version that introduced each item.
REFUSE_KEYS: Final[tuple[tuple[int, str], ...]] = tuple(
    (LATER_KEYS.get(key, 1), key)
    for key in sorted(DEVICE_WIDE_KEYS - FIXED_DEVICE_KEYS)
)
REFUSE_PREFIXES: Final[tuple[tuple[int, str], ...]] = tuple(
    (LATER_PREFIXES.get(prefix, 1), prefix) for prefix in DEVICE_WIDE_KEY_PREFIXES
)

KEY_NAME: Final = re.compile(r"KEYCODE_[A-Z0-9_]{1,40}")

# The names a ``[keys]`` table may hold.
KEYS_TABLE_KEYS: Final = frozenset({"refuse", "refuse_prefixes", "remove"})


def key_identity(name: str) -> str:
    """Check a key name of the file; return what makes two names equal."""
    if not KEY_NAME.fullmatch(name):
        msg = f"{name!r} does not match KEYCODE_[A-Z0-9_]{{1,40}}"
        raise ValueError(msg)
    return name


def removal_warnings(
    removed: Sequence[str], prefixes: Sequence[str]
) -> tuple[str, ...]:
    """Return the warnings for the ``[keys] remove`` entries that change nothing."""
    return tuple(
        f"[keys] remove lists {key}, which is always refused; the entry has no effect"
        for key in removed
        if key in FIXED_DEVICE_KEYS
    ) + tuple(
        f"[keys] remove lists {key}, which a refused prefix still covers;"
        " the entry has no effect"
        for key in removed
        if key not in FIXED_DEVICE_KEYS and key.startswith(tuple(prefixes))
    )


def with_fixed_keys(refused: Sequence[str]) -> tuple[str, ...]:
    """Return `refused` followed by every fixed key it does not hold."""
    return (*refused, *sorted(FIXED_DEVICE_KEYS - set(refused)))
