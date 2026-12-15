"""The source and the docs of uicrawl name no moved command as a uiprobe command.

``crawl``, ``init``, ``tree`` and the other commands that left ``uiprobe``
(``tap``, ``swipe``, ``key``, ``type``, ``launch``, ``vibrate``) are named
with their new program. Neither src/uicrawl nor docs/uicrawl/*.md writes
``uiprobe crawl`` or ``uiprobe -s SERIAL tap`` and the like.
"""

from __future__ import annotations

import re
from pathlib import Path

import uicrawl

WORDS = (
    "crawl",
    "init",
    "tree",
    "tap",
    "swipe",
    "key",
    "type",
    "launch",
    "vibrate",
)
SRC = Path(uicrawl.__file__).parent
ROOT = next(
    path
    for path in Path(__file__).resolve().parents
    if (path / "pyproject.toml").is_file()
)
DOCS = ROOT / "docs" / "uicrawl"

# An old command named as a uiprobe command: "uiprobe tap", "uiprobe -s SERIAL
# type", in text and in docstrings alike.
OLD_COMMAND = re.compile(
    r"\buiprobe(?:\s+(?:-s|--serial)\s+\S+)?\s+(" + "|".join(sorted(WORDS)) + r")\b"
)


def _hits(files: list[Path]) -> list[str]:
    found = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if OLD_COMMAND.search(line):
                found.append(f"{path.name}:{number}: {line.strip()}")
    return found


def test_the_source_names_no_moved_command_as_a_uiprobe_command() -> None:
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 10, files
    assert _hits(files) == []


def test_the_docs_name_no_moved_command_as_a_uiprobe_command() -> None:
    files = sorted(DOCS.glob("*.md"))
    assert len(files) >= 3, files
    assert _hits(files) == []


def test_the_source_checker_finds_each_form() -> None:
    for text in (
        "uiprobe tap",
        "use uiprobe key enter",
        "uiprobe -s SERIAL type T",
        "uiprobe -s emulator-5554 tap",
        "uiprobe --serial SERIAL crawl",
    ):
        assert OLD_COMMAND.search(text), text
    for text in ("uidrive tap", "uiprobe dump", "uiprobe tapping", "uiprobe-exit"):
        assert not OLD_COMMAND.search(text), text
