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
    # Every SHA-256 of the page, so that an old one cannot stay next to the new.
    assert re.findall(r"\b[0-9a-fA-F]{64}\b", text) == [JAR_SHA256]
    assert f"the constant `JAR_SHA256` in that file, `{JAR_SHA256}`" in text
