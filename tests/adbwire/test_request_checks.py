# Copied from NekoBend/adbwire, tests/test_request_checks.py, commit 5c5f88befe103cfbec1e2e717365b6d4a5fbdc06.
"""Tests of the source scanners in request_checks.py."""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest

from .request_checks import computed_marks, read_only_sites, writes

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path


def write(folder: Path, source: str) -> list[Path]:
    path = folder / "a.py"
    path.write_text(textwrap.dedent(source), encoding="utf-8")
    return [path]


def test_the_marks_of_every_kind_of_scope_are_counted_once(folder: Path) -> None:
    files = write(
        folder,
        """
        x._shell("a", read_only=True)
        class C:
            y = x._call(f, changing=False)
            def plain(self):
                self._shell("a", read_only=True)
                self._shell("b", read_only=True)
                def inner():
                    return self._shell_text("c", read_only=True)
                return lambda: self._shell("d", read_only=True)
            async def later(self):
                await self._shell("a", read_only=True)
        """,
    )
    assert read_only_sites(files, folder) == {
        ("a.py", "<module>"): 1,
        ("a.py", "C"): 1,
        ("a.py", "C.plain"): 3,
        ("a.py", "C.plain.inner"): 1,
        ("a.py", "C.later"): 1,
    }


def test_what_is_not_marked_read_only_is_not_counted(folder: Path) -> None:
    files = write(
        folder,
        """
        def f(x):
            x._shell("a")
            x._shell("a", read_only=False)
            x._call(g, changing=True)
            x.other("a", read_only=True)
        """,
    )
    assert read_only_sites(files, folder) == {}
    assert computed_marks(files, folder) == {}


def test_keywords_behind_two_stars_are_never_read(folder: Path) -> None:
    files = write(
        folder,
        """
        def written_out(x):
            x._shell("a", **{"read_only": True})
        def unknown(x, more):
            x._shell("a", **more)
            x._shell("b", **more, **more)
        def no_request(x, more):
            x.other("a", **more)
        """,
    )
    assert read_only_sites(files, folder) == {}
    assert computed_marks(files, folder) == {
        ("a.py", "written_out", "**"): 1,
        ("a.py", "unknown", "**"): 3,
    }


def test_a_flag_that_is_no_bool_is_reported(folder: Path) -> None:
    files = write(
        folder,
        """
        def f(x):
            x._shell("a", read_only=1)
            x._call(g, changing=0)
        """,
    )
    assert read_only_sites(files, folder) == {}
    assert computed_marks(files, folder) == {
        ("a.py", "f", "read_only"): 1,
        ("a.py", "f", "changing"): 1,
    }


def test_a_source_may_begin_with_a_byte_order_mark(folder: Path) -> None:
    path = folder / "a.py"
    path.write_bytes(b"\xef\xbb\xbfx._floor = 1\n")
    assert writes("_floor", [path], folder) == {("a.py", "<module>")}


def test_methods_of_one_name_are_told_apart(folder: Path) -> None:
    files = write(
        folder,
        """
        class A:
            def f(self, flag):
                self._shell("a", read_only=True)
        class B:
            def f(self, flag):
                self._shell("a", read_only=flag)
                self._shell("b", read_only=flag)
        """,
    )
    assert read_only_sites(files, folder) == {("a.py", "A.f"): 1}
    assert computed_marks(files, folder) == {("a.py", "B.f", "read_only"): 2}


def test_the_head_of_a_definition_is_in_the_scope_around_it(folder: Path) -> None:
    files = write(
        folder,
        """
        class C(x._shell("base", read_only=True)):
            @x._shell("decorator", read_only=True)
            def f(self, a=x._shell("default", read_only=True)):
                pass
        """,
    )
    assert read_only_sites(files, folder) == {
        ("a.py", "<module>"): 1,
        ("a.py", "C"): 2,
    }


def test_a_computed_mark_is_named_where_it_stands(folder: Path) -> None:
    files = write(
        folder,
        """
        async def outer(x, flag):
            await x._call(f, changing=not flag)
            def inner():
                x._shell("a", read_only=flag)
                parser.set_defaults(read_only=flag)  # no request
        def other(x, flag):
            parser.set_defaults(changing=flag)
        """,
    )
    assert computed_marks(files, folder) == {
        ("a.py", "outer", "changing"): 1,
        ("a.py", "outer.inner", "read_only"): 1,
    }


@pytest.mark.parametrize(
    "line",
    [
        "x._floor = 1",
        "x._floor += 1",
        "x._floor: int = 1",
        "del x._floor",
        "_floor = 1",
        "(_floor := 1)",
        "setattr(x, '_floor', 1)",
        "a, x._floor = 1, 2",
        "for x._floor in y: pass",
        "with y as x._floor: pass",
        "[x for x._floor in y]",
        "builtins.setattr(x, '_floor', 1)",
        "from y import z as _floor",
        "import _floor.z",
        "match x:\n        case [_floor, *_]: pass",
        "match x:\n        case [*_floor]: pass",
        "try: pass\n    except OSError as _floor: pass",
        "@property\n    def _floor(self): pass",
        "class _floor: pass",
        "async def _floor(): pass",
        "vars(x)['_floor'] = ()",
        "x.__dict__['_floor'] = ()",
        "del vars(x)['_floor']",
        "vars(x)['_floor'] += 1",
        "delattr(x, '_floor')",
        "object.__setattr__(x, '_floor', 1)",
        "object.__delattr__(x, '_floor')",
        "vars(x).setdefault('_floor', ())",
        "vars(x).pop('_floor', None)",
        "vars(x).update(_floor=())",
        "vars(x).update({'_floor': ()})",
        "vars(x).update([('_floor', ())])",
        "vars(x).update(**{'_floor': ()})",
        "x.__dict__ |= {'_floor': ()}",
        "vars(x).__setitem__('_floor', ())",
        "dict.__delitem__(vars(x), '_floor')",
        "setattr(x, 'other', '_floor')",  # one too many, on purpose
        "match x:\n        case {'a': 1, **_floor}: pass",
    ],
)
def test_every_write_of_a_name_is_found(folder: Path, line: str) -> None:
    files = write(folder, f"def f(x):\n    {line}\nasync def g(x):\n    {line}\n")
    assert writes("_floor", files, folder) == {("a.py", "f"), ("a.py", "g")}


def test_a_read_of_a_name_is_no_write(folder: Path) -> None:
    files = write(
        folder,
        """
        def f(x, y):
            x._floor: int
            x._floor.y = 1
            y[x._floor] = 1
            vars(x)["_floor"]: int
            vars(x).update(y, a=x._floor)
            return x._floor or vars(x)["_floor"] or getattr(x, "_floor")
        """,
    )
    assert writes("_floor", files, folder) == set()
