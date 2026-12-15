"""The uicrawl command line prints its own name in its error lines."""

from __future__ import annotations

import pytest

import uicrawl.cli


@pytest.mark.parametrize(
    ("run", "name"),
    [
        (uicrawl.cli.run, "uicrawl"),
    ],
)
def test_each_program_names_itself(
    run: object, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert callable(run)
    assert run(["nosuch"]) == 2
    assert capsys.readouterr().err.startswith(f"{name}: error: ")
    for module in (uicrawl.cli,):
        assert module._program().name == module.__name__.split(".")[0] == "uicrawl"
