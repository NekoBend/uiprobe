"""The version of uicrawl is the one of pyproject.toml, and its program prints it."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

import stateset
import uicrawl
import uidrive
import uiprobe
from uicrawl import cli as uicrawl_cli

ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)


@pytest.mark.parametrize("package", [uicrawl], ids=lambda package: package.__name__)
def test_every_package_version_matches_pyproject(package):
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]
    assert package.__version__ == project["version"]


def test_a_program_prints_the_version_of_its_own_package(monkeypatch, capsys):
    assert uicrawl_cli.run(["--version"]) == 0
    assert capsys.readouterr().out == f"uicrawl {uicrawl.__version__}\n"
    monkeypatch.setattr(uicrawl, "__version__", "9.9.9")
    assert uicrawl_cli.run(["--version"]) == 0
    assert capsys.readouterr().out == "uicrawl 9.9.9\n"


@pytest.mark.parametrize(
    "other", [uiprobe, uidrive, stateset], ids=lambda package: package.__name__
)
def test_the_version_of_another_package_does_not_change_the_program(
    other, monkeypatch, capsys
):
    assert uicrawl_cli.run(["--version"]) == 0
    before = capsys.readouterr().out
    monkeypatch.setattr(other, "__version__", "9.9.9")
    assert uicrawl_cli.run(["--version"]) == 0
    assert capsys.readouterr().out == before == f"uicrawl {uicrawl.__version__}\n"
