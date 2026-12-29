"""The version of stateset is the one of pyproject.toml, and its program prints it."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import stateset
import stateset.cli
import uiprobe

if TYPE_CHECKING:
    import pytest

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
    # A copy of stateset installed by another distribution can be imported
    # first; the tests would then run that copy and not this source.
    assert Path(stateset.__file__).resolve().parent == ROOT / "src" / "stateset"


def test_the_package_is_built() -> None:
    names = pyproject()["tool"]["uv"]["build-backend"]["module-name"]
    assert "stateset" in ([names] if isinstance(names, str) else names)


def test_the_version_matches_pyproject() -> None:
    assert stateset.__version__ == project()["version"]


def test_the_program_is_the_one_installed() -> None:
    assert project()["scripts"]["stateset"] == "stateset.cli:main"


def test_the_program_prints_the_version_of_its_own_package(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(stateset, "__version__", "9.9.9")
    assert stateset.cli.run(["--version"]) == 0
    assert capsys.readouterr().out == "stateset 9.9.9\n"


def test_the_version_of_another_package_does_not_change_the_program(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(uiprobe, "__version__", "9.9.9")
    assert stateset.cli.run(["--version"]) == 0
    assert capsys.readouterr().out == f"stateset {stateset.__version__}\n"
