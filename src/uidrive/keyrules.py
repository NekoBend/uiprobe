"""The part of the settings file that the ``key`` command uses: ``[keys]``.

`read_key_rules` reads the settings file for ``uidrive key``: the file must
be readable and valid TOML, and only ``format_version``, ``defaults_version``
(which say how ``[keys]`` reads) and the ``[keys]`` table are checked, so an
error in another table does not stop ``key``. The crawl reads the whole file
with the same rules for ``[keys]`` (`uicrawl.settings.load_settings`). Here
too: the key names a file may list, the keys and prefixes a file receives
from a later defaults version, the table's allowed names, the warnings for
``remove`` and the fixed keys that are always refused.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from uidrive.keys import (
    DEVICE_WIDE_KEY_PREFIXES,
    DEVICE_WIDE_KEYS,
    FIXED_DEVICE_KEYS,
)
from uidrive.settingsfile import (
    DEFAULTS_VERSION,
    FORMAT_VERSION,
    merge_versioned,
    read_toml,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Sequence
    from pathlib import Path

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


@dataclass(frozen=True, slots=True)
class KeyRules:
    """What ``[keys]`` of a settings file says: the refused keys (the fixed
    keys always among them), the refused prefixes, the file and the warnings
    about ``[keys] remove`` entries that change nothing."""

    source: Path
    refused_keys: tuple[str, ...]
    refused_key_prefixes: tuple[str, ...]
    warnings: tuple[str, ...]


def read_key_rules(path: str | os.PathLike[str]) -> KeyRules:
    """Read the ``[keys]`` lists of the settings file `path` for ``uidrive key``.

    The file is read and parsed as for the crawl (`read_toml`); then only
    ``format_version`` and ``defaults_version`` (which say how the lists
    read) and the ``[keys]`` table are checked, with the crawl's rules and
    messages. Other tables and keys are not looked at. The result holds the
    same lists as the crawl's reader gives for the file.

    Raises:
        SettingsError: The file cannot be read, is not valid TOML, or one of
            the checked values is invalid; the message names the file and the
            key.
    """
    location, reader, parsed = read_toml(path)
    reader.integer(parsed, "", "format_version", 1, FORMAT_VERSION)
    version = reader.integer(parsed, "", "defaults_version", 1, DEFAULTS_VERSION)
    keys = reader.table(parsed, "keys", KEYS_TABLE_KEYS)
    listed = reader.strings(keys, "keys", "refuse", key_identity)
    prefix_listed = reader.strings(keys, "keys", "refuse_prefixes", key_identity)
    removed = reader.strings(keys, "keys", "remove", key_identity, optional=True)
    refused = merge_versioned(
        listed, removed, REFUSE_KEYS, version, key_identity, DEFAULTS_VERSION
    )
    prefixes = merge_versioned(
        prefix_listed, removed, REFUSE_PREFIXES, version, key_identity, DEFAULTS_VERSION
    )
    return KeyRules(
        source=location,
        refused_keys=with_fixed_keys(refused),
        refused_key_prefixes=prefixes,
        warnings=removal_warnings(removed, prefixes),
    )
