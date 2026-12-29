"""The checks of the old names never import uicrawl or uidrive.

Both have a repository of their own and may be installed beside uiprobe. The
tables of the old names hold their modules, and looking one up with an import
would run whatever is installed under that name.
"""

from __future__ import annotations

import importlib
import importlib.abc
import sys
from typing import TYPE_CHECKING

import pytest

from tests import (
    test_adbguest_names_used,
    test_adbwire_names_used,
    test_old_names,
    test_stateset_names_used,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _is_moved(name: str) -> bool:
    return name.split(".")[0] in test_old_names.ROWS_ELSEWHERE


class _Watch(importlib.abc.MetaPathFinder):
    """Note every import of a moved tool and stop it, so an installed one never
    runs."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def find_spec(self, fullname, path, target=None):  # noqa: ARG002
        if _is_moved(fullname):
            self.asked.append(fullname)
            msg = f"No module named {fullname!r}"
            raise ModuleNotFoundError(msg, name=fullname)


@pytest.fixture
def watch(monkeypatch: pytest.MonkeyPatch) -> _Watch:
    for name in [n for n in sys.modules if _is_moved(n)]:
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
        test_old_names.test_every_removed_module_of_the_base_is_in_the_table,
        test_old_names.test_every_public_name_of_the_base_still_has_a_place,
    ],
    ids=lambda check: f"{check.__module__}.{check.__name__}",
)
def test_no_check_of_the_old_names_imports_a_moved_tool(
    check: Callable[[], object], watch: _Watch
) -> None:
    check()
    assert watch.asked == []


def test_the_moved_tools_are_these() -> None:
    assert set(test_old_names.ROWS_ELSEWHERE) == {"uicrawl", "uidrive"}


@pytest.mark.parametrize("tool", ["uicrawl", "uidrive"])
def test_the_watch_sees_an_import_and_stops_it(
    tool: str, watch: _Watch, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An installed tool, which would leave a file behind if it ran.
    ran = tmp_path / "ran"
    package = tmp_path / tool
    package.mkdir()
    code = f"open({str(ran)!r}, 'w').close()\n"
    for name in ("__init__.py", "settings.py"):
        (package / name).write_text(code, encoding="utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    assert test_old_names.is_gone(f"{tool}.settings")
    assert watch.asked == []  # known without an import
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(f"{tool}.settings")
    assert watch.asked == [tool]
    assert not ran.exists()
