"""The version of stateset is the one of pyproject.toml, and its program prints it."""

from __future__ import annotations

import re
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


def built(manifest: dict) -> list[str]:
    """Return the packages that the project builds: the listed ones, or the one
    of its own name."""
    uv = manifest.get("tool", {}).get("uv", {}).get("build-backend", {})
    names = uv.get("module-name", manifest["project"]["name"])
    return [names] if isinstance(names, str) else names


def spare(manifest: dict) -> list[str]:
    """Return what a project named stateset holds beyond stateset's own part.

    Another project may build stateset together with other packages."""
    project = manifest["project"]
    if project["name"] != "stateset":
        return []
    needed = {re.split(r"[ @<>=!~;\[]", line)[0] for line in project["dependencies"]}
    return sorted(
        {*built(manifest), *project["scripts"]} - {"stateset"}
        | needed ^ {"adbguest", "adbwire", "uiprobe"}
    )


def test_the_package_is_built() -> None:
    assert "stateset" in built(pyproject())
    assert spare(pyproject()) == []


def test_a_spare_or_missing_entry_of_the_project_is_found() -> None:
    manifest: dict = {
        "project": {
            "name": "stateset",
            "scripts": {"stateset": "stateset.cli:main"},
            "dependencies": ["adbguest @ git+x", "adbwire @ git+y", "uiprobe>=0"],
        }
    }
    assert built(manifest) == ["stateset"]
    assert spare(manifest) == []
    manifest["tool"] = {"uv": {"build-backend": {"module-name": ["stateset", "other"]}}}
    manifest["project"]["scripts"]["program"] = "stateset.cli:main"
    manifest["project"]["dependencies"][0] = "requests"
    assert spare(manifest) == ["adbguest", "other", "program", "requests"]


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
