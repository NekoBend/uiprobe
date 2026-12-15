"""The Python examples of the docs import what exists.

Every ```python block of README.md and docs/ is parsed, and each of its
imports is run: the module must import and every name taken from it must be
there. Nothing else of an example runs here (the examples talk to a device),
except the dry run of docs/uicrawl/python.md, which runs as written against
the fake device.
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from adbwire import adb
from tests.fake_device import El, FakeAndroid, Screen

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
BLOCK = re.compile(r"^```python\n(.*?)^```", re.MULTILINE | re.DOTALL)


def examples() -> list[tuple[str, str]]:
    """Every python example of the docs, with where it is."""
    found = []
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        for number, match in enumerate(BLOCK.finditer(text), 1):
            found.append(
                (f"{path.relative_to(ROOT).as_posix()}#{number}", match.group(1))
            )
    return found


EXAMPLES = examples()


def test_the_docs_have_python_examples() -> None:
    assert len(EXAMPLES) >= 8
    assert {where.split("#")[0] for where, _ in EXAMPLES} >= {
        "README.md",
        "docs/python.md",
        "docs/uidrive/python.md",
        "docs/uicrawl/python.md",
    }


@pytest.mark.parametrize(("where", "code"), EXAMPLES, ids=[w for w, _ in EXAMPLES])
def test_every_import_of_an_example_exists(where: str, code: str) -> None:
    tree = ast.parse(code, filename=where)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                importlib.import_module(alias.name)
        elif isinstance(node, ast.ImportFrom):
            assert node.module is not None
            assert node.level == 0
            module = importlib.import_module(node.module)
            for alias in node.names:
                assert hasattr(module, alias.name), (where, node.module, alias.name)


def test_the_dry_run_example_runs_as_written(
    fake_adb: FakeAdbServer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    [code] = [
        code
        for where, code in EXAMPLES
        if where.startswith("docs/uicrawl/python.md") and "preview(" in code
    ]
    app = "com.example.app"
    FakeAndroid(
        fake_adb,
        "emulator-5554",
        (
            Screen(
                "main",
                f"{app}/.Main",
                (
                    El((40, 300, 280, 360), text="Help", go="main"),
                    El((40, 500, 280, 560), text="Coupon", go="main"),
                ),
            ),
        ),
        start="main",
    )
    # `Device()` of the example uses the default address: the fake's.
    monkeypatch.setattr(
        adb,
        "DEFAULT_SERVER",
        adb.ServerAddress("127.0.0.1", fake_adb.port, is_default=True),
    )
    exec(compile(code, "docs/uicrawl/python.md", "exec"), {})  # noqa: S102
    lines = capsys.readouterr().out.splitlines()
    # One pressable element (its id and point), one skipped for the word.
    assert len(lines) == 2
    assert "deny_word" in lines[1]
