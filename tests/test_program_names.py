"""Each program's error and warning lines start with its own name, also when
programs run at once.

The name is passed with every report and kept nowhere else, so two
``run()`` calls that overlap in two threads each print their own name.
"""

from __future__ import annotations

import threading

import pytest

import stateset.cli
import uicrawl.cli
import uidrive.cli
import uiprobe.cli
from uiprobe import _clishared


def test_two_runs_that_overlap_each_print_their_own_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    inside = threading.Event()
    go_on = threading.Event()

    def slow(_args: object) -> int:
        inside.set()
        assert go_on.wait(10)
        msg = "bad value"
        raise ValueError(msg)

    monkeypatch.setitem(stateset.cli._HANDLERS, "vibrate", slow)
    codes: dict[str, int] = {}

    def in_thread() -> None:
        codes["stateset"] = stateset.cli.run(["vibrate"])

    thread = threading.Thread(target=in_thread)
    thread.start()
    try:
        assert inside.wait(10)
        # While stateset is in the middle of its run, the others report.
        codes["uiprobe"] = uiprobe.cli.run(["tap"])
        codes["uidrive"] = uidrive.cli.run(["bad"])
        codes["uicrawl"] = uicrawl.cli.run(["bad"])
    finally:
        go_on.set()
        thread.join(10)
    assert codes == {"stateset": 2, "uiprobe": 2, "uidrive": 2, "uicrawl": 2}
    lines = capsys.readouterr().err.splitlines()
    assert lines[0] == 'uiprobe: error: "uiprobe tap" moved to "uidrive tap"'
    assert lines[1].startswith("uidrive: error: argument COMMAND: invalid choice")
    assert lines[2].startswith("uicrawl: error: argument COMMAND: invalid choice")
    assert lines[3] == "stateset: error: bad value"
    assert len(lines) == 4


def test_the_reporting_parts_take_the_name_and_keep_none() -> None:
    # No module-level state holds a program name any more.
    names = [name for name in vars(_clishared) if "running" in name.lower()]
    assert names == []


@pytest.mark.parametrize(
    ("run", "name"),
    [
        (uiprobe.cli.run, "uiprobe"),
        (uidrive.cli.run, "uidrive"),
        (stateset.cli.run, "stateset"),
        (uicrawl.cli.run, "uicrawl"),
    ],
)
def test_each_program_names_itself(
    run: object, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert callable(run)
    assert run(["nosuch"]) == 2
    assert capsys.readouterr().err.startswith(f"{name}: error: ")
    for module in (uiprobe.cli, uidrive.cli, stateset.cli, uicrawl.cli):
        assert module._program().name == module.__name__.split(".")[0]
