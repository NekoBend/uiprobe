"""The help of the crawl command quotes the app stop with its user."""

from __future__ import annotations

import pytest

from tests import family


def invoke(capsys, *argv: str) -> tuple[int, str, str]:
    code = family.run(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize(
    ("command", "quoted"),
    [
        ("crawl", "am force-stop --user current"),
    ],
)
def test_help_quotes_the_commands_with_their_user(capsys, command, quoted):
    # The help names the app stop as it is sent.
    code, out, _ = invoke(capsys, command, "--help")
    assert code == 0
    assert quoted in " ".join(out.split())
