"""One commit of adbwire: the one required, locked, installed and copied from.

adbwire is a dependency, fetched from its repository at a full commit id. Parts
of its tests are copied to tests/adbwire, and the first line of each copy names
the file and the commit it comes from. Whether the text of a copy is the one of
that commit cannot be told here.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import importlib.metadata
import json
import re
import tomllib
from pathlib import Path

import pytest

import adbwire

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tests" / "adbwire"
ADDRESS = "https://github.com/NekoBend/adbwire.git"
# Kept in this repository, so it is no copy.
OWN = {"offline_rules.py"}
# The copies, each named: one that goes or comes has to be noted here.
COPIES = (
    "__init__.py",
    "conftest.py",
    "connect_diagnostic.py",
    "fake_adb_server.py",
    "helpers.py",
    "offline_check.py",
    "pin_device.py",
    "request_checks.py",
    "test_connect_diagnostic.py",
    "test_fake_adb_server.py",
    "test_file_guard.py",
    "test_network_guard.py",
    "test_offline_check.py",
    "test_open_streams.py",
    "test_promised_names.py",
    "test_request_checks.py",
)


def _toml(name: str) -> dict:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def required_commit() -> str:
    """The commit in pyproject.toml; it must be a full id."""
    (requirement,) = _toml("pyproject.toml")["project"]["dependencies"]
    found = re.fullmatch(
        rf"adbwire @ git\+{re.escape(ADDRESS)}@([0-9a-f]{{40}})", requirement
    )
    assert found, requirement
    return found[1]


def test_the_lock_holds_the_required_commit() -> None:
    commit = required_commit()
    packages = _toml("uv.lock")["package"]
    (package,) = [p for p in packages if p["name"] == "adbwire"]
    assert package["source"] == {"git": f"{ADDRESS}?rev={commit}#{commit}"}
    # uiprobe's own entry: that it needs adbwire, and which.
    (own,) = [p for p in packages if p["name"] == "uiprobe"]
    assert own["dependencies"] == [{"name": "adbwire"}]
    assert own["metadata"]["requires-dist"] == [
        {"name": "adbwire", "git": f"{ADDRESS}?rev={commit}"}
    ]


def test_the_folder_holds_the_copies_and_what_is_kept_here() -> None:
    found = {path.relative_to(FOLDER).as_posix() for path in FOLDER.rglob("*.py")}
    assert found == {*COPIES, *OWN}


@pytest.mark.parametrize("name", COPIES)
def test_the_first_line_of_a_copy_names_its_file_and_the_commit(name: str) -> None:
    first = (FOLDER / name).read_text(encoding="utf-8").partition("\n")[0]
    commit = required_commit()
    assert first == f"# Copied from NekoBend/adbwire, tests/{name}, commit {commit}."


@pytest.mark.parametrize("name", sorted(OWN))
def test_a_file_kept_here_does_not_say_it_is_a_copy(name: str) -> None:
    assert "Copied from" not in (FOLDER / name).read_text(encoding="utf-8")


def test_the_installed_adbwire_is_the_required_commit() -> None:
    # Fails in an environment that was not synced after the commit changed.
    text = importlib.metadata.distribution("adbwire").read_text("direct_url.json")
    assert text is not None, "adbwire was not installed from its repository"
    source = json.loads(text)
    assert source["url"] == ADDRESS
    assert source["vcs_info"]["commit_id"] == required_commit()


def test_the_installed_adbwire_has_the_locked_version() -> None:
    (package,) = [p for p in _toml("uv.lock")["package"] if p["name"] == "adbwire"]
    assert package["version"] == importlib.metadata.version("adbwire")
    assert package["version"] == adbwire.__version__


def test_the_imported_adbwire_is_the_installed_one() -> None:
    loaded = Path(adbwire.__file__).resolve()
    installed = importlib.metadata.distribution("adbwire").locate_file(
        "adbwire/__init__.py"
    )
    assert loaded == Path(str(installed)).resolve()
    assert not loaded.is_relative_to(ROOT / "src")


def test_the_installed_files_are_those_of_the_distribution() -> None:
    # Another distribution that holds an adbwire of its own, as older versions of
    # uiprobe do, would write over them.
    # RECORD is read as it is: importlib.metadata.files leaves out missing files.
    text = importlib.metadata.distribution("adbwire").read_text("RECORD")
    assert text is not None
    recorded = {
        name: digest
        for name, digest, _size in csv.reader(text.splitlines())
        if name.startswith("adbwire/") and "/__pycache__/" not in name
    }
    folder = Path(adbwire.__file__).parent
    present = {
        path.relative_to(folder.parent).as_posix()
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    assert "adbwire/adb.py" in present
    assert present == set(recorded)
    for name, digest in recorded.items():
        content = (folder.parent / name).read_bytes()
        found = base64.urlsafe_b64encode(hashlib.sha256(content).digest())
        assert digest == "sha256=" + found.rstrip(b"=").decode("ascii"), name


def test_the_wheel_does_not_hold_adbwire() -> None:
    build = _toml("pyproject.toml")["tool"]["uv"]["build-backend"]
    assert "adbwire" not in build["module-name"]
    assert not (ROOT / "src" / "adbwire" / "__init__.py").exists()
