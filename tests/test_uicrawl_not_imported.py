"""The checks of the old names never import uicrawl.

uicrawl has a repository of its own and may be installed beside uiprobe. The
tables of the old names hold its modules, and looking one up with an import
would run whatever is installed under that name.
"""

from __future__ import annotations

import importlib.abc
import sys
from typing import TYPE_CHECKING

import pytest

from tests import (
    test_adbguest_names_used,
    test_adbwire_names_used,
    test_old_names,
    test_stateset_names_used,
    test_uidrive_names_used,
)

if TYPE_CHECKING:
    from collections.abc import Callable


class _Watch(importlib.abc.MetaPathFinder):
    """Note every import of uicrawl; find nothing."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def find_spec(self, fullname, path, target=None):  # noqa: ARG002
        if fullname.split(".")[0] == "uicrawl":
            self.asked.append(fullname)


@pytest.fixture
def watch(monkeypatch: pytest.MonkeyPatch) -> _Watch:
    for name in [n for n in sys.modules if n.split(".")[0] == "uicrawl"]:
        monkeypatch.delitem(sys.modules, name)
    found = _Watch()
    monkeypatch.setattr(sys, "meta_path", [found, *sys.meta_path])
    return found


@pytest.mark.parametrize(
    "check",
    [
        test_adbguest_names_used.old_names_paths,
        test_adbwire_names_used.old_names_paths,
        test_stateset_names_used.old_names_paths,
        test_uidrive_names_used.old_names_paths,
        test_old_names.test_every_removed_module_of_the_base_is_in_the_table,
        test_old_names.test_every_public_name_of_the_base_still_has_a_place,
    ],
    ids=lambda check: f"{check.__module__}.{check.__name__}",
)
def test_no_check_of_the_old_names_imports_uicrawl(
    check: Callable[[], object], watch: _Watch
) -> None:
    check()
    assert watch.asked == []


def test_the_watch_sees_an_import(watch: _Watch) -> None:
    test_old_names.is_gone("uicrawl.settings")
    assert watch.asked
