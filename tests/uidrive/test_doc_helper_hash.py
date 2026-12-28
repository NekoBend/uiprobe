"""docs/uidrive/commands.md names the SHA-256 of the clipboard helper that is sent.

The hash is written by hand in the documentation and as `JAR_SHA256` in
`adbguest.clipjar`. This test fails when only one of them changes.
"""

from __future__ import annotations

import re
from pathlib import Path

from adbguest.clipjar import JAR_SHA256

DOC = Path(__file__).resolve().parents[2] / "docs" / "uidrive" / "commands.md"


def test_the_docs_name_the_hash_of_the_helper_that_is_sent() -> None:
    text = DOC.read_text(encoding="utf-8")
    # Every long run of hex digits, not only those of 64: a digit too many or too
    # few is a wrong hash too. The same hash may be named more than once.
    named = {run.lower() for run in re.findall(r"[0-9a-fA-F]{32,}", text)}
    assert named == {JAR_SHA256}
