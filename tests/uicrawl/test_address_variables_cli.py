"""``ANDROID_ADB_SERVER_ADDRESS`` and the port rules end to end, for uicrawl.

The variable is read as the host of the adb server, as adb reads it: the crawl
command connects there and never starts adb for it.
"""

from __future__ import annotations

import importlib
import json
from typing import TYPE_CHECKING

import pytest

from adbwire import adb
from tests.adbwire.helpers import unused_port

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


def run_json(
    run: Callable[[Sequence[str]], int],
    capsys: pytest.CaptureFixture[str],
    *argv: str,
) -> tuple[int, dict]:
    code = run([*argv, "--json"])
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, json.loads(captured.out)


@pytest.fixture
def no_default_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default address is a port nothing listens on, and adb is not found."""
    monkeypatch.setattr(
        adb, "DEFAULT_SERVER", adb.ServerAddress("127.0.0.1", 1, is_default=True)
    )
    for variable in ("UIPROBE_ADB", "ADBWIRE_ADB", "ADB_SERVER_SOCKET"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("PATH", "")


@pytest.mark.usefixtures("no_default_server")
@pytest.mark.parametrize(
    ("program", "argv"),
    [
        ("uicrawl", ["crawl", "com.example.shop"]),
    ],
)
def test_every_program_connects_where_the_variable_says(
    program: str,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    connections: list[tuple[object, ...]],
    processes: list[list[str]],
    tmp_path: Path,
) -> None:
    # The device choice is shared, so each program goes to the same address
    # and starts no adb for it.
    from uicrawl.settings import SETTINGS_FILE, render_default_settings

    monkeypatch.chdir(tmp_path)
    (tmp_path / SETTINGS_FILE).write_text(render_default_settings(), encoding="utf-8")
    port = unused_port()
    # Not 127.0.0.1, the host used when only the port is set.
    monkeypatch.setenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.2")
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(port))
    run = importlib.import_module(f"{program}.cli").run
    code, payload = run_json(run, capsys, *argv)
    assert code == 3
    details = payload["error"]["details"]
    assert details["address"] == f"tcp:127.0.0.2:{port}"
    assert details["start_skipped"] == "address_not_default"
    assert {target[:2] for target in connections} == {("127.0.0.2", port)}
    assert processes == []
