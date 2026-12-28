"""The version of uidrive is the one of pyproject.toml, and its program prints it."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import stateset
import uidrive
import uidrive.cli
import uiprobe

if TYPE_CHECKING:
    from types import ModuleType

ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)


def pyproject() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def project() -> dict:
    return pyproject()["project"]


def test_the_package_under_test_is_the_source_next_to_the_tests() -> None:
    # A copy of uidrive installed by another distribution can be imported
    # first; the tests would then run that copy and not this source.
    assert Path(uidrive.__file__).resolve().parent == ROOT / "src" / "uidrive"


def test_the_package_is_built() -> None:
    names = pyproject()["tool"]["uv"]["build-backend"]["module-name"]
    assert "uidrive" in ([names] if isinstance(names, str) else names)


def test_the_version_matches_pyproject() -> None:
    assert uidrive.__version__ == project()["version"]


def test_the_program_is_the_one_installed() -> None:
    assert project()["scripts"]["uidrive"] == "uidrive.cli:main"


def test_the_program_prints_the_version_of_its_own_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(uidrive, "__version__", "9.9.9")
    assert uidrive.cli.run(["--version"]) == 0
    assert capsys.readouterr().out == "uidrive 9.9.9\n"


@pytest.mark.parametrize(
    "other", [uiprobe, stateset], ids=lambda package: package.__name__
)
def test_the_version_of_another_package_does_not_change_the_program(
    other: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(other, "__version__", "9.9.9")
    assert uidrive.cli.run(["--version"]) == 0
    assert capsys.readouterr().out == f"uidrive {uidrive.__version__}\n"
