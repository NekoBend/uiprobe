"""Where tests/names_reader.py reads the source of a target from."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests import names_reader

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty src that stands for the checkout's, on sys.path."""
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setattr(names_reader, "SRC", src)
    monkeypatch.syspath_prepend(str(src))
    return src


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """Make up an installed package; returns the folder it is installed in."""

    def make(package: str) -> Path:
        site = tmp_path / "site"
        (site / package).mkdir(parents=True)
        (site / package / "__init__.py").write_text("", encoding="utf-8")
        (site / package / "part.py").write_text("", encoding="utf-8")
        monkeypatch.syspath_prepend(str(site))
        return site

    return make


def test_a_package_of_this_checkout_is_read_from_src() -> None:
    assert names_reader.source_root("uiprobe") == names_reader.SRC
    assert "uiprobe.cli" in names_reader.target("uiprobe").modules


def test_an_installed_package_is_read_where_it_is(checkout, install) -> None:
    site = install("made_up_installed")
    assert not (checkout / "made_up_installed").exists()
    assert names_reader.source_root("made_up_installed") == site
    target = names_reader.target("made_up_installed")
    assert target.modules == {"made_up_installed", "made_up_installed.part"}


def test_a_package_in_src_and_installed_is_read_from_src(checkout, install) -> None:
    site = install("made_up_twice")  # comes first on sys.path
    (checkout / "made_up_twice").mkdir()
    (checkout / "made_up_twice" / "__init__.py").write_text("", encoding="utf-8")
    assert (site / "made_up_twice" / "part.py").is_file()
    assert names_reader.source_root("made_up_twice") == checkout
    assert names_reader.target("made_up_twice").modules == {"made_up_twice"}


def test_a_leftover_folder_gives_the_installed_package(checkout, install) -> None:
    cache = checkout / "made_up_leftover" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "part.cpython-312.pyc").write_bytes(b"")
    site = install("made_up_leftover")
    assert names_reader.source_root("made_up_leftover") == site
    target = names_reader.target("made_up_leftover.part")
    assert target.modules == {"made_up_leftover.part"}


def test_a_package_that_is_nowhere_raises(checkout) -> None:
    (checkout / "made_up_missing").mkdir()
    with pytest.raises(ModuleNotFoundError) as error:
        names_reader.target("made_up_missing")
    assert str(checkout) in str(error.value)
    assert "none is installed" in str(error.value)
