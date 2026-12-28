"""The exit codes of the errors that the uidrive command line reports.

Every error class of the public API of uidrive is raised from a command
handler and reported through `uidrive.cli.run`, as text and as JSON, with its
code and number, both written out here. The numbers themselves are in the
table that every command line shares (`uiprobe._clishared.EXIT_CODES`).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, NoReturn

import pytest

import uidrive
import uidrive.cli
from uiprobe.errors import UiprobeError

if TYPE_CHECKING:
    import argparse

# The code and exit number of each error class that uidrive offers.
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


def test_the_table_holds_every_error_class_of_the_public_api() -> None:
    offered = {
        name
        for name in uidrive.__all__
        if isinstance(getattr(uidrive, name), type)
        and issubclass(getattr(uidrive, name), UiprobeError)
    }
    assert offered == set(TABLE)


@pytest.mark.parametrize("name", sorted(TABLE))
@pytest.mark.parametrize("as_json", [False, True])
def test_uidrive_reports_a_class_with_its_number(
    name: str,
    *,
    as_json: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(_args: argparse.Namespace) -> NoReturn:
        raise getattr(uidrive, name)("a message", details={"key": 1})

    monkeypatch.setitem(uidrive.cli._HANDLERS, "key", fail)
    code, number = TABLE[name]
    argv = ["key", "back", *(["--json"] if as_json else [])]
    assert uidrive.cli.run(argv) == number
    captured = capsys.readouterr()
    if as_json:
        assert captured.err == ""
        assert json.loads(captured.out) == {
            "schema": "uiprobe.error/1",
            "error": {"code": code, "message": "a message", "details": {"key": 1}},
        }
    else:
        assert captured.out == ""
        assert captured.err == "uidrive: error: a message\n"
