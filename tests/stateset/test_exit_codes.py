"""The exit codes of the errors that the stateset command line reports.

Every subclass of `UiprobeError` that stateset offers is raised from a command
handler and reported through `stateset.cli.run`, as text and as JSON, with its
code and number, both written out here. Every other subclass of `UiprobeError`
that stateset and the packages it uses define, the private ones included, has
its code in the table that every command line shares
(`uiprobe._clishared.EXIT_CODES`) and is reported with that number.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest

import stateset
import stateset.cli
from uiprobe._clishared import EXIT_CODES
from uiprobe.errors import UiprobeError

if TYPE_CHECKING:
    import argparse

# The code and exit number of each error class that stateset offers.
TABLE = {
    "AdbError": ("adb_error", 10),
    "AdbServerUnavailableError": ("adb_server_unavailable", 3),
    "DeviceNotFoundError": ("device_not_found", 4),
    "DeviceOfflineError": ("device_offline", 5),
    "DeviceUnauthorizedError": ("device_unauthorized", 5),
    "DumpError": ("dump_failed", 11),
    "ElementNotFoundError": ("element_not_found", 12),
    "ElementNotVisibleError": ("element_not_visible", 12),
    "InputFailedError": ("input_failed", 14),
    "LaunchFailedError": ("launch_failed", 15),
    "MultipleDevicesError": ("multiple_devices", 4),
    "MultipleElementsError": ("multiple_elements", 13),
    "ScreenshotFailedError": ("screenshot_failed", 16),
    "UiprobeError": ("internal_error", 1),
}


# The number of every code that stateset can report, one that no class of its API
# has included.
NUMBERS = {**dict(TABLE.values()), "file_error": 1}


# The packages whose error classes stateset can meet.
PACKAGES = ("adbwire", "adbguest", "stateset", "uiprobe")


def error_classes() -> list[type[UiprobeError]]:
    """Return every error class of `PACKAGES`, the base class included.

    Every module of the packages is imported first, so that each class that
    is defined anywhere in them is found.
    """
    for package in PACKAGES:
        init = importlib.import_module(package).__file__
        assert init is not None, package
        folder = Path(init).parent
        files = sorted(folder.rglob("*.py"))
        assert files, package
        for path in files:
            parts = [package, *path.relative_to(folder).with_suffix("").parts]
            if parts[-1] == "__init__":
                parts.pop()
            importlib.import_module(".".join(parts))
    found: list[type[UiprobeError]] = []
    todo: list[type[UiprobeError]] = [UiprobeError]
    while todo:
        cls = todo.pop()
        if cls.__module__.split(".")[0] in PACKAGES and cls not in found:
            found.append(cls)
        todo.extend(cls.__subclasses__())
    return sorted(found, key=lambda cls: f"{cls.__module__}.{cls.__qualname__}")


ERROR_CLASSES = error_classes()


def test_every_error_class_is_found() -> None:
    names = {f"{cls.__module__}.{cls.__qualname__}" for cls in ERROR_CLASSES}
    assert {
        "adbwire.errors.AdbwireError",
        "adbwire.errors.InputFailedError",
        "uiprobe.device.reads._NoDumpError",
        "uiprobe.pngfile.PngFileError",
    } <= names


@pytest.mark.parametrize("cls", ERROR_CLASSES, ids=lambda cls: cls.__qualname__)
@pytest.mark.parametrize("as_json", [False, True])
def test_stateset_reports_every_class_by_the_shared_table(
    cls: type[UiprobeError],
    *,
    as_json: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = cls.__new__(cls)
    UiprobeError.__init__(error, "a message", details={"key": 1})

    def fail(_args: argparse.Namespace) -> NoReturn:
        raise error

    monkeypatch.setitem(stateset.cli._HANDLERS, "vibrate", fail)
    assert EXIT_CODES[cls.code] == NUMBERS[cls.code]
    assert "exit_code" not in vars(cls)
    assert not hasattr(cls, "to_dict")
    argv = ["vibrate", *(["--json"] if as_json else [])]
    assert stateset.cli.run(argv) == NUMBERS[cls.code]
    captured = capsys.readouterr()
    if as_json:
        assert captured.err == ""
        assert json.loads(captured.out) == {
            "schema": "uiprobe.error/1",
            "error": {"code": cls.code, "message": "a message", "details": {"key": 1}},
        }
    else:
        assert captured.out == ""
        assert captured.err == "stateset: error: a message\n"


def test_the_table_holds_every_error_class_of_the_public_api() -> None:
    offered = {
        name
        for name in stateset.__all__
        if isinstance(getattr(stateset, name), type)
        and issubclass(getattr(stateset, name), UiprobeError)
    }
    assert offered == set(TABLE)


@pytest.mark.parametrize("name", sorted(TABLE))
@pytest.mark.parametrize("as_json", [False, True])
def test_stateset_reports_a_class_with_its_number(
    name: str,
    *,
    as_json: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(_args: argparse.Namespace) -> NoReturn:
        raise getattr(stateset, name)("a message", details={"key": 1})

    monkeypatch.setitem(stateset.cli._HANDLERS, "vibrate", fail)
    code, number = TABLE[name]
    argv = ["vibrate", *(["--json"] if as_json else [])]
    assert stateset.cli.run(argv) == number
    captured = capsys.readouterr()
    if as_json:
        assert captured.err == ""
        assert json.loads(captured.out) == {
            "schema": "uiprobe.error/1",
            "error": {"code": code, "message": "a message", "details": {"key": 1}},
        }
    else:
        assert captured.out == ""
        assert captured.err == "stateset: error: a message\n"


@pytest.mark.parametrize("details", [None, {}])
def test_an_error_without_details_leaves_them_out(
    details: dict[str, object] | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(_args: argparse.Namespace) -> NoReturn:
        raise stateset.LaunchFailedError("a message", details=details)

    monkeypatch.setitem(stateset.cli._HANDLERS, "launch", fail)
    assert stateset.cli.run(["launch", "com.example.shop", "--json"]) == 15
    assert json.loads(capsys.readouterr().out) == {
        "schema": "uiprobe.error/1",
        "error": {"code": "launch_failed", "message": "a message"},
    }


@pytest.mark.parametrize(
    ("raised", "number", "code"),
    [(KeyboardInterrupt, 130, "interrupted"), (RuntimeError, 1, "internal_error")],
)
def test_a_failure_that_is_no_error_class_has_its_number(
    raised: type[BaseException],
    number: int,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(_args: argparse.Namespace) -> NoReturn:
        raise raised

    monkeypatch.setitem(stateset.cli._HANDLERS, "vibrate", fail)
    assert stateset.cli.run(["vibrate", "--json"]) == number
    assert json.loads(capsys.readouterr().out)["error"]["code"] == code


def test_a_wrong_option_has_its_number_and_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def reached(_args: argparse.Namespace) -> NoReturn:
        pytest.fail("the command was run")

    monkeypatch.setitem(stateset.cli._HANDLERS, "vibrate", reached)
    assert stateset.cli.run(["vibrate", "--json", "--ms", "0"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "usage_error"
