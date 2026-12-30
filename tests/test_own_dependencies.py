"""One commit of adbguest and of adbwire: required, locked, installed, copied from.

Both are dependencies, each fetched from its own repository at a full commit id.
Parts of their tests are copied to tests/adbguest and tests/adbwire, and the first
line of each copy names the file and the commit it comes from. Whether the text of
a copy is the one of that commit cannot be told here.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import importlib.metadata
import io
import json
import os
import re
import tomllib
from pathlib import Path

import pytest

import adbguest
import adbwire

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = (adbguest, adbwire)
NAMES = ("adbguest", "adbwire")
# The copies, each named: one that goes or comes has to be noted here.
COPIES = {
    "adbguest": (
        "__init__.py",
        "test_promised_names.py",
    ),
    "adbwire": (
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
    ),
}
# Kept in this repository, so it is no copy.
OWN = {"adbguest": (), "adbwire": ("offline_rules.py",)}


def _toml(name: str) -> dict:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def _address(name: str) -> str:
    return f"https://github.com/NekoBend/{name}.git"


def required_commits() -> dict[str, str]:
    """The commit of each dependency in pyproject.toml; it must be a full id."""
    commits = {}
    for requirement in _toml("pyproject.toml")["project"]["dependencies"]:
        name = requirement.partition(" @ ")[0]
        found = re.fullmatch(
            rf"{re.escape(name)} @ git\+{re.escape(_address(name))}@([0-9a-f]{{40}})",
            requirement,
        )
        assert found, requirement
        commits[name] = found[1]
    return commits


def locked(name: str) -> dict:
    """The entry of the package `name` in uv.lock."""
    (package,) = [p for p in _toml("uv.lock")["package"] if p["name"] == name]
    return package


def test_the_dependencies_are_the_ones_checked_here() -> None:
    assert tuple(required_commits()) == NAMES
    assert tuple(package.__name__ for package in PACKAGES) == NAMES
    assert tuple(COPIES) == tuple(OWN) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_the_lock_holds_the_required_commit(name: str) -> None:
    commit = required_commits()[name]
    package = locked(name)
    assert package["source"] == {
        "git": f"{_address(name)}?rev={commit}#{commit}",
    }
    # It brings no other package with it.
    assert "dependencies" not in package


def test_the_lock_says_that_uiprobe_needs_them() -> None:
    own = locked("uiprobe")
    assert own["dependencies"] == [{"name": name} for name in NAMES]
    assert own["metadata"]["requires-dist"] == [
        {"name": name, "git": f"{_address(name)}?rev={commit}"}
        for name, commit in required_commits().items()
    ]


@pytest.mark.parametrize("name", NAMES)
def test_the_folder_holds_the_copies_and_what_is_kept_here(name: str) -> None:
    folder = ROOT / "tests" / name
    found = {path.relative_to(folder).as_posix() for path in folder.rglob("*.py")}
    assert found == {*COPIES[name], *OWN[name]}


@pytest.mark.parametrize(
    ("name", "file"), [(name, file) for name in NAMES for file in COPIES[name]]
)
def test_the_first_line_of_a_copy_names_its_file_and_the_commit(
    name: str, file: str
) -> None:
    text = (ROOT / "tests" / name / file).read_text(encoding="utf-8")
    commit = required_commits()[name]
    assert text.partition("\n")[0] == (
        f"# Copied from NekoBend/{name}, tests/{file}, commit {commit}."
    )


@pytest.mark.parametrize(
    ("name", "file"), [(name, file) for name in NAMES for file in OWN[name]]
)
def test_a_file_kept_here_does_not_say_it_is_a_copy(name: str, file: str) -> None:
    text = (ROOT / "tests" / name / file).read_text(encoding="utf-8")
    assert "Copied from" not in text


@pytest.mark.parametrize("name", NAMES)
def test_the_installed_one_is_of_the_required_commit(name: str) -> None:
    # Fails in an environment that was not synced after the commit changed.
    text = importlib.metadata.distribution(name).read_text("direct_url.json")
    assert text is not None, f"{name} was not installed from its repository"
    source = json.loads(text)
    assert source["url"] == _address(name)
    assert source["vcs_info"]["commit_id"] == required_commits()[name]


@pytest.mark.parametrize("package", PACKAGES, ids=lambda package: package.__name__)
def test_the_installed_one_has_the_locked_version(package) -> None:
    version = locked(package.__name__)["version"]
    assert version == importlib.metadata.version(package.__name__)
    assert version == package.__version__


@pytest.mark.parametrize("package", PACKAGES, ids=lambda package: package.__name__)
def test_the_imported_one_is_the_installed_one(package) -> None:
    loaded = Path(package.__file__).resolve()
    name = package.__name__
    installed = importlib.metadata.distribution(name).locate_file(f"{name}/__init__.py")
    assert loaded == Path(str(installed)).resolve()
    assert not loaded.is_relative_to(ROOT / "src")


def _placed(path: Path) -> Path:
    """`path` in one written form, so that two of them can be compared. A link in
    the place of the file itself is kept: an installer may link to its cache."""
    path = Path(os.path.normpath(path))
    return path.parent.resolve() / path.name


def _recorded(record: str, site: Path, name: str) -> dict[Path, str]:
    """The files of the package `name` in the text of a RECORD, with their digests.
    Compiled files are left out."""
    folder = (site / name).resolve()
    recorded = {}
    for file, digest, _size in csv.reader(record.splitlines()):
        path = _placed(site / file)
        if path.is_relative_to(folder) and "__pycache__" not in path.parts:
            recorded[path] = digest
    return recorded


def record_problems(record: str, site: Path, name: str) -> list[str]:
    """What differs between the files of the package `name` in the folder `site`
    and `record`, the text of a RECORD that was installed there.

    A path in it is relative to `site` or absolute, and is written with the
    separators of the system or with ``/``. Its digest names the algorithm; a file
    without one only has to be there. Compiled files are left out.
    """
    folder = (site / name).resolve()
    recorded = _recorded(record, site, name)
    present = {
        path
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    problems = [f"missing: {path.name}" for path in recorded.keys() - present]
    problems += [f"not recorded: {path.name}" for path in present - recorded.keys()]
    for path in recorded.keys() & present:
        algorithm, _, expected = recorded[path].partition("=")
        if not algorithm:
            continue
        content = hashlib.new(algorithm, path.read_bytes()).digest()
        found = base64.urlsafe_b64encode(content).rstrip(b"=").decode("ascii")
        if found != expected:
            problems.append(f"changed: {path.name}")
    return sorted(problems)


@pytest.mark.parametrize("package", PACKAGES, ids=lambda package: package.__name__)
def test_the_installed_files_are_those_of_the_distribution(package) -> None:
    # Another distribution that holds a package of the same name, as older versions
    # of uiprobe do, would write over them.
    # RECORD is read as it is: importlib.metadata.files leaves out missing files.
    name = package.__name__
    distribution = importlib.metadata.distribution(name)
    record = distribution.read_text("RECORD")
    assert record is not None
    site = Path(str(distribution.locate_file("")))
    assert (site / name).resolve() / "__init__.py" in _recorded(record, site, name)
    assert record_problems(record, site, name) == []


def _digest(content: bytes, algorithm: str = "sha256") -> str:
    digest = hashlib.new(algorithm, content).digest()
    return f"{algorithm}={base64.urlsafe_b64encode(digest).rstrip(b'=').decode()}"


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """A made-up folder of installed packages, with the package `pkg` in it."""
    folder = tmp_path / "site"
    (folder / "pkg" / "__pycache__").mkdir(parents=True)
    (folder / "pkg" / "__init__.py").write_bytes(b"a = 1\n")
    (folder / "pkg" / "part.py").write_bytes(b"b = 2\n")
    (folder / "pkg" / "__pycache__" / "part.pyc").write_bytes(b"compiled")
    return folder


def test_a_record_may_write_a_path_in_each_way(site: Path) -> None:
    first, second = _digest(b"a = 1\n"), _digest(b"b = 2\n")
    for path in (
        "pkg/part.py",
        os.path.join("pkg", "part.py"),  # noqa: PTH118 - the system's separator
        "./pkg/part.py",
        "../site/pkg/part.py",
        str(site / "pkg" / "part.py"),
        (site / "pkg" / "part.py").as_posix(),
    ):
        # Written as CSV: an absolute path may hold a comma.
        text = io.StringIO()
        csv.writer(text).writerows(
            [
                ("pkg/__init__.py", first, "6"),
                (path, second, "6"),
                ("other/x.py", "", ""),
            ]
        )
        assert record_problems(text.getvalue(), site, "pkg") == [], path


def test_a_record_may_reach_the_package_through_a_link(site: Path) -> None:
    link = site.parent / "linked"
    link.mkdir()
    try:
        (link / "pkg").symlink_to(site / "pkg", target_is_directory=True)
    except OSError:
        pytest.skip("no link can be made here")
    record = "pkg/__init__.py,,\npkg/part.py,,\n"
    assert record_problems(record, link, "pkg") == []
    record = "pkg/__init__.py,,\n"
    assert record_problems(record, link, "pkg") == ["not recorded: part.py"]


@pytest.mark.parametrize("algorithm", ["sha256", "sha384", "sha512"])
def test_the_digest_is_checked_by_the_algorithm_it_names(
    site: Path, algorithm: str
) -> None:
    good, bad = _digest(b"b = 2\n", algorithm), _digest(b"b = 3\n", algorithm)
    record = "pkg/__init__.py,,\npkg/part.py,"
    assert record_problems(f"{record}{good},6\n", site, "pkg") == []
    assert record_problems(f"{record}{bad},6\n", site, "pkg") == ["changed: part.py"]


def test_a_file_without_a_digest_only_has_to_be_there(site: Path) -> None:
    record = "pkg/__init__.py,,\npkg/part.py,,\n"
    assert record_problems(record, site, "pkg") == []
    record += "pkg/gone.py,,\n"
    assert record_problems(record, site, "pkg") == ["missing: gone.py"]


def test_a_file_that_is_not_recorded_is_found(site: Path) -> None:
    record = "pkg/__init__.py,,\npkg/__pycache__/part.pyc,,\n"
    assert record_problems(record, site, "pkg") == ["not recorded: part.py"]


@pytest.mark.parametrize("name", NAMES)
def test_the_wheel_does_not_hold_it(name: str) -> None:
    build = _toml("pyproject.toml")["tool"]["uv"]["build-backend"]
    assert name not in build["module-name"]
    assert not (ROOT / "src" / name / "__init__.py").exists()
