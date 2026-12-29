"""The version is written in pyproject.toml, the package and the README."""

from __future__ import annotations

import io
import re
import tomllib
from pathlib import Path

import pytest

import uiprobe
from uiprobe import cli as uiprobe_cli

ROOT = Path(__file__).resolve().parent.parent


class _ClosedPipe(io.StringIO):
    """A stdout whose reader is gone: every write fails."""

    def write(self, _text: str) -> int:
        raise BrokenPipeError

    def flush(self) -> None:
        raise BrokenPipeError


def _pyproject():
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def test_the_uiprobe_tested_is_the_one_of_this_checkout():
    # The checks that read the source follow the imported package, which can be the
    # one of another checkout when the environment was not synced here.
    assert Path(uiprobe.__file__).resolve() == ROOT / "src" / "uiprobe" / "__init__.py"


def test_the_package_version_matches_pyproject():
    assert uiprobe.__version__ == _pyproject()["project"]["version"]


def test_the_wheel_holds_uiprobe_alone():
    # The build backend takes the package that is named as the project, unless its
    # table names others; src holds no other package.
    data = _pyproject()
    assert data["project"]["name"] == "uiprobe"
    assert data["build-system"]["build-backend"] == "uv_build"
    table = data["tool"].get("uv", {}).get("build-backend", {})
    assert not {"module-name", "module-root", "namespace", "data"} & set(table)
    packages = [path.parent.name for path in (ROOT / "src").glob("*/__init__.py")]
    assert packages == ["uiprobe"]


def test_the_one_program_installed_is_uiprobe():
    assert _pyproject()["project"]["scripts"] == {"uiprobe": "uiprobe.cli:main"}


def test_the_program_prints_the_version_of_its_package(monkeypatch, capsys):
    monkeypatch.setattr(uiprobe, "__version__", "9.9.9")
    assert uiprobe_cli.run(["--version"]) == 0
    assert capsys.readouterr().out == "uiprobe 9.9.9\n"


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
