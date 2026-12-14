"""The exit-code table of the command lines (`uiprobe._clishared.EXIT_CODES`).

The table holds every error code that docs/output.md lists, with its number,
and nothing else; its values are also written out below (`EXPECTED`). It is
the only place of the numbers: the error classes carry their code only, and
every command line of the family (uiprobe, uidrive, stateset, uicrawl) takes
the number and writes the error object from the code. For every code of a
class the table has a number, every program reports each class with it, and
the pairs of the failures that only the command line reports (`USAGE_ERROR`,
`INTERRUPTED`, `INTERNAL_ERROR`) agree with the table. adbwire knows neither
the numbers nor the schema of the error object.
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import pytest

import adbwire.errors
from uiprobe._clishared import (
    EXIT_CODES,
    INTERNAL_ERROR,
    INTERRUPTED,
    USAGE_ERROR,
    _error_object,
    _Program,
    _report_failure,
)
from uiprobe.errors import UiprobeError

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("adbwire", "adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")

# docs/output.md, "Exit codes": the code of every error and its number.
EXPECTED = {
    "internal_error": 1,
    "file_error": 1,
    "run_folder_error": 1,
    "usage_error": 2,
    "adb_server_unavailable": 3,
    "device_not_found": 4,
    "multiple_devices": 4,
    "device_offline": 5,
    "device_unauthorized": 5,
    "adb_error": 10,
    "dump_failed": 11,
    "element_not_found": 12,
    "element_not_visible": 12,
    "multiple_elements": 13,
    "input_failed": 14,
    "launch_failed": 15,
    "screenshot_failed": 16,
    "not_emulator": 17,
    "interrupted": 130,
}

# The failures that no error class stands for: the command line reports them.
CLI_PAIRS = (USAGE_ERROR, INTERRUPTED, INTERNAL_ERROR)


def documented_codes() -> dict[str, int]:
    """Return every code of the exit-code table of docs/output.md, with its number."""
    text = (ROOT / "docs" / "output.md").read_text(encoding="utf-8")
    section = text.split("\n## Exit codes\n", 1)[1].split("\n## ", 1)[0]
    found: dict[str, int] = {}
    for line in section.splitlines():
        row = re.match(r"\| (\d+) \| ([^|]*) \|", line)
        if row is None:
            continue
        for code in re.findall(r"`([a-z_]+)`", row.group(2)):
            assert code not in found, code
            found[code] = int(row.group(1))
    return found


def error_classes() -> list[type[UiprobeError]]:
    """Return every error class of the packages, the base class included.

    Every module of the packages is imported first, so that each class that
    is defined anywhere in them is found.
    """
    for package in PACKAGES:
        folder = ROOT / "src" / package
        for path in sorted(folder.rglob("*.py")):
            parts = path.relative_to(ROOT / "src").with_suffix("").parts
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


def test_the_table_holds_every_code_with_its_number() -> None:
    assert EXIT_CODES == EXPECTED
    assert list(EXIT_CODES) == list(EXPECTED)


def test_the_table_is_the_one_of_the_docs() -> None:
    assert documented_codes() == EXIT_CODES


def test_the_table_is_on_the_command_line_side() -> None:
    # Not in adbwire, whose errors are the transport's.
    assert not hasattr(adbwire.errors, "EXIT_CODES")


def test_every_error_class_is_found() -> None:
    names = {f"{cls.__module__}.{cls.__qualname__}" for cls in ERROR_CLASSES}
    assert {
        "adbwire.errors.AdbwireError",
        "adbwire.errors.AdbServerUnavailableError",
        "uicrawl.errors.NotEmulatorError",
        "uiprobe.pngfile.PngFileError",
        "uicrawl.htmlfile.HtmlFileError",
        "uicrawl.runlog.RunFolderError",
    } <= names


@pytest.mark.parametrize("cls", ERROR_CLASSES, ids=lambda cls: cls.__qualname__)
def test_the_table_has_the_code_of_every_class(cls: type[UiprobeError]) -> None:
    assert cls.code in EXIT_CODES
    assert "exit_code" not in vars(cls)
    assert not hasattr(cls, "to_dict")


PROGRAMS = ("uiprobe", "uidrive", "stateset", "uicrawl")


@pytest.mark.parametrize("program", PROGRAMS)
@pytest.mark.parametrize("cls", ERROR_CLASSES, ids=lambda cls: cls.__qualname__)
@pytest.mark.parametrize("as_json", [False, True])
def test_every_program_reports_a_class_by_the_table(
    program: str,
    cls: type[UiprobeError],
    *,
    as_json: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = cls.__new__(cls)
    UiprobeError.__init__(error, "a message", details={"key": 1})
    run = importlib.import_module(f"{program}.cli")._program()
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
        # Outside a run the line starts with uiprobe's name; a run uses its own.
        assert captured.err == "uiprobe: error: a message\n"


def test_adbwire_holds_no_exit_code_and_no_error_schema() -> None:
    for path in sorted((ROOT / "src" / "adbwire").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "exit_code" not in text, path
        assert "uiprobe.error" not in text, path
        assert "UiprobeError" not in text, path
        assert "EXIT_CODES" not in text, path
    assert not hasattr(adbwire.errors, "ERROR_SCHEMA")


def test_the_schema_name_is_unchanged() -> None:
    assert _error_object("adb_error", "m") == {
        "schema": "uiprobe.error/1",
        "error": {"code": "adb_error", "message": "m"},
    }


@pytest.mark.parametrize("pair", CLI_PAIRS, ids=lambda pair: pair[0])
def test_the_pairs_of_the_command_line_and_the_table_agree(
    pair: tuple[str, int],
) -> None:
    code, status = pair
    assert EXIT_CODES[code] == status


def test_every_code_of_the_table_has_a_class_or_a_pair() -> None:
    codes = {cls.code for cls in ERROR_CLASSES} | {code for code, _ in CLI_PAIRS}
    assert codes == set(EXIT_CODES)
