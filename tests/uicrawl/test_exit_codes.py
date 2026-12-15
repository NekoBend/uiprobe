"""The uicrawl command line reports every error class by the exit-code table.

The table (`uiprobe._clishared.EXIT_CODES`) is the only place of the numbers:
the error classes carry their code only, and the command line takes the number
and writes the error object from the code. Here `uicrawl` reports each error
class derived from `UiprobeError`, its own and those of the packages it builds
on, as text and as JSON, with the number of the table. The three of them that
uicrawl defines (`NotEmulatorError`, `HtmlFileError`, `RunFolderError`) have
their code and number in the table.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

import uicrawl.cli
from uiprobe._clishared import (
    EXIT_CODES,
    _error_object,
    _Program,
    _report_failure,
)
from uiprobe.errors import UiprobeError

PACKAGES = ("adbwire", "adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")

# Every error class that uicrawl defines: its code and its exit number.
UICRAWL_CLASSES = {
    "NotEmulatorError": ("not_emulator", 17),
    "HtmlFileError": ("file_error", 1),
    "RunFolderError": ("run_folder_error", 1),
}


def error_classes() -> list[type[UiprobeError]]:
    """Return every error class of the packages, the base class included.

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
            parts = (package, *path.relative_to(folder).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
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
DEFINED_HERE = [
    cls for cls in ERROR_CLASSES if cls.__module__.split(".")[0] == "uicrawl"
]


def test_uicrawl_defines_exactly_these_error_classes() -> None:
    names = [cls.__qualname__ for cls in DEFINED_HERE]
    assert sorted(names) == sorted(UICRAWL_CLASSES)


@pytest.mark.parametrize("cls", DEFINED_HERE, ids=lambda cls: cls.__qualname__)
def test_the_table_has_the_code_and_number_of_every_class(
    cls: type[UiprobeError],
) -> None:
    code, number = UICRAWL_CLASSES[cls.__qualname__]
    assert cls.code == code
    assert EXIT_CODES[cls.code] == number
    assert "exit_code" not in vars(cls)
    assert not hasattr(cls, "to_dict")


@pytest.mark.parametrize("cls", ERROR_CLASSES, ids=lambda cls: cls.__qualname__)
@pytest.mark.parametrize("as_json", [False, True])
def test_every_program_reports_a_class_by_the_table(
    cls: type[UiprobeError],
    *,
    as_json: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    program = "uicrawl"
    error = cls.__new__(cls)
    UiprobeError.__init__(error, "a message", details={"key": 1})
    run = uicrawl.cli._program()
    assert isinstance(run, _Program)
    assert run.name == program
    code = _report_failure(error, run, as_json=as_json)
    assert code == EXIT_CODES[cls.code]
    captured = capsys.readouterr()
    if as_json:
        assert captured.err == ""
        assert json.loads(captured.out) == _error_object(
            cls.code, "a message", {"key": 1}
        )
    else:
        assert captured.out == ""
        assert captured.err == f"{program}: error: a message\n"
