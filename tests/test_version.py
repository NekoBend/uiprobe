"""The version is written in pyproject.toml, the package and the README."""

from __future__ import annotations

import io
import re
import tomllib
from pathlib import Path

import pytest

import adbguest
import adbwire
import stateset
import uicrawl
import uidrive
import uiprobe
from stateset import cli as stateset_cli
from uicrawl import cli as uicrawl_cli
from uidrive import cli as uidrive_cli
from uiprobe import cli as uiprobe_cli

ROOT = Path(__file__).resolve().parent.parent


class _ClosedPipe(io.StringIO):
    """A stdout whose reader is gone: every write fails."""

    def write(self, _text: str) -> int:
        raise BrokenPipeError

    def flush(self) -> None:
        raise BrokenPipeError


PACKAGES = (adbwire, adbguest, uiprobe, stateset, uidrive, uicrawl)


@pytest.mark.parametrize("package", PACKAGES, ids=lambda package: package.__name__)
def test_every_package_version_matches_pyproject(package):
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]
    assert package.__version__ == project["version"]


def test_the_packages_tested_are_the_packages_built():
    with (ROOT / "pyproject.toml").open("rb") as handle:
        built = tomllib.load(handle)["tool"]["uv"]["build-backend"]["module-name"]
    assert sorted(package.__name__ for package in PACKAGES) == sorted(built)


PROGRAMS = {
    "uiprobe": (uiprobe, uiprobe_cli.run),
    "stateset": (stateset, stateset_cli.run),
    "uidrive": (uidrive, uidrive_cli.run),
    "uicrawl": (uicrawl, uicrawl_cli.run),
}


def test_the_programs_tested_are_the_programs_installed():
    with (ROOT / "pyproject.toml").open("rb") as handle:
        scripts = tomllib.load(handle)["project"]["scripts"]
    assert sorted(PROGRAMS) == sorted(scripts)
    for name, (package, _run) in PROGRAMS.items():
        assert scripts[name] == f"{package.__name__}.cli:main"


def _version_lines(capsys):
    lines = {}
    for name, (_package, run) in PROGRAMS.items():
        assert run(["--version"]) == 0
        lines[name] = capsys.readouterr().out
    return lines


def test_every_program_prints_its_name_and_the_version_today(capsys):
    with (ROOT / "pyproject.toml").open("rb") as handle:
        version = tomllib.load(handle)["project"]["version"]
    assert _version_lines(capsys) == {name: f"{name} {version}\n" for name in PROGRAMS}


@pytest.mark.parametrize("name", list(PROGRAMS))
def test_a_program_prints_the_version_of_its_own_package(name, monkeypatch, capsys):
    before = _version_lines(capsys)
    monkeypatch.setattr(PROGRAMS[name][0], "__version__", "9.9.9")
    after = _version_lines(capsys)
    assert after[name] == f"{name} 9.9.9\n"
    assert {n: line for n, line in after.items() if n != name} == {
        n: line for n, line in before.items() if n != name
    }


def test_the_readme_names_the_version():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    named = re.findall(r"\bversion (\d[0-9A-Za-z.+]*[0-9A-Za-z])", readme)
    assert named
    assert set(named) == {uiprobe.__version__}


def test_version_prints_one_line_and_exits_zero(capsys):
    assert uiprobe_cli.run(["--version"]) == 0
    captured = capsys.readouterr()
    assert captured.out == f"uiprobe {uiprobe.__version__}\n"
    assert captured.err == ""


def test_version_stays_one_line_in_a_narrow_terminal(monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "18")
    assert uiprobe_cli.run(["--version"]) == 0
    assert capsys.readouterr().out == f"uiprobe {uiprobe.__version__}\n"


def test_version_ignores_json(capsys):
    assert uiprobe_cli.run(["--json", "--version"]) == 0
    assert capsys.readouterr().out == f"uiprobe {uiprobe.__version__}\n"


def test_version_to_a_closed_output_exits_one(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdout", _ClosedPipe())
    assert uiprobe_cli.run(["--version"]) == 1
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("command", ["devices", "dump"])
def test_version_after_a_command_is_a_usage_error(capsys, command):
    assert uiprobe_cli.run([command, "--version"]) == 2
    assert "--version" in capsys.readouterr().err
