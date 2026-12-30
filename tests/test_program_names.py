"""Each program's error and warning lines start with its own name, also when
programs run at once.

The name is passed with every report and kept nowhere else, so two
``run()`` calls that overlap in two threads each print their own name.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest

import uiprobe.cli
from uiprobe import _clishared

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

    from uiprobe._clishared import _Parser, _Program

OTHER = "othertool"


def other_program(handler: Callable[[argparse.Namespace], int]) -> _Program:
    """A made-up program with one command, ``work``, built on the shared parts as
    the tools in other repositories are."""

    def build() -> _Parser:
        parser = _clishared._new_parser(OTHER, "1.2.3")
        commands = parser.add_subparsers(
            dest="command", required=True, metavar="COMMAND"
        )
        _clishared._add_common_options(commands.add_parser("work"), in_command=True)
        return parser

    return _clishared._Program(OTHER, build, {"work": handler})


def test_a_run_that_reports_while_another_is_active_prints_its_own_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The other program starts first and uiprobe second; it reports while
    # uiprobe is still in the middle of its run, then uiprobe reports.
    first_inside = threading.Event()
    second_inside = threading.Event()
    first_done = threading.Event()

    def first(_args: object) -> int:
        first_inside.set()
        assert second_inside.wait(10)
        msg = "from the first run"
        raise ValueError(msg)

    def second(_args: object) -> int:
        second_inside.set()
        assert first_done.wait(10)
        msg = "from the second run"
        raise ValueError(msg)

    monkeypatch.setitem(uiprobe.cli._HANDLERS, "devices", second)
    codes: dict[str, int] = {}

    def run_first() -> None:
        codes[OTHER] = _clishared._run(["work"], other_program(first))

    def run_second() -> None:
        codes["uiprobe"] = uiprobe.cli.run(["devices"])

    one = threading.Thread(target=run_first)
    two = threading.Thread(target=run_second)
    one.start()
    try:
        assert first_inside.wait(10)
        two.start()
        one.join(10)
    finally:
        first_done.set()
        second_inside.set()
        # Join the second run only if it started, so that a failure above
        # shows as itself and not as a join of a thread never started.
        if two.ident is not None:
            two.join(10)
    assert codes == {OTHER: 2, "uiprobe": 2}
    assert capsys.readouterr().err.splitlines() == [
        "othertool: error: from the first run",
        "uiprobe: error: from the second run",
    ]


def test_two_runs_that_overlap_each_print_their_own_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    inside = threading.Event()
    go_on = threading.Event()

    def slow(_args: object) -> int:
        inside.set()
        assert go_on.wait(10)
        msg = "bad value"
        raise ValueError(msg)

    codes: dict[str, int] = {}

    def in_thread() -> None:
        codes[OTHER] = _clishared._run(["work"], other_program(slow))

    thread = threading.Thread(target=in_thread)
    thread.start()
    try:
        assert inside.wait(10)
        # While the other program is in the middle of its run, uiprobe reports.
        codes["uiprobe"] = uiprobe.cli.run(["tap"])
        codes["uiprobe bad"] = uiprobe.cli.run(["bad"])
    finally:
        go_on.set()
        thread.join(10)
    assert codes == {OTHER: 2, "uiprobe": 2, "uiprobe bad": 2}
    lines = capsys.readouterr().err.splitlines()
    assert lines[0] == 'uiprobe: error: "uiprobe tap" moved to "uidrive tap"'
    assert lines[1].startswith("uiprobe: error: argument COMMAND: invalid choice")
    assert lines[2] == "othertool: error: bad value"
    assert len(lines) == 3


def test_the_reporting_parts_take_the_name_and_keep_none() -> None:
    # No module-level state holds a program name any more.
    names = [name for name in vars(_clishared) if "running" in name.lower()]
    assert names == []


@pytest.mark.parametrize(
    "program",
    [uiprobe.cli._program(), other_program(lambda _args: 0)],
    ids=lambda program: program.name,
)
def test_each_program_names_itself(
    program: _Program, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _clishared._run(["nosuch"], program) == 2
    assert capsys.readouterr().err.startswith(f"{program.name}: error: ")


def test_uiprobes_command_line_is_named_uiprobe(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert uiprobe.cli._program().name == "uiprobe"
    assert uiprobe.cli.run(["nosuch"]) == 2
    assert capsys.readouterr().err.startswith("uiprobe: error: ")
