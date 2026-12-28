"""Which requests of uidrive through the pin are marked as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``). `READ_ONLY` lists every place in
src/uidrive that marks a request read-only, so a new one has to be added here
on purpose, and no mark is computed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import uidrive

UIDRIVE_DIR = Path(uidrive.__file__).parent

# (file under the package, enclosing function): how many marked requests
READ_ONLY = {
    ("input.py", "scroll_display"): 1,
    ("input.py", "_wheel_supported"): 1,
}

REQUESTS = frozenset({"_shell", "_shell_text", "_call"})
MARKS = {"read_only": True, "changing": False}


def marks(source: str) -> tuple[list[str], list[str]]:
    """Return the enclosing function of each request that `source` marks
    read-only, and of each mark that is not written out as a literal."""
    marked: list[str] = []
    computed: list[str] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        if isinstance(node, ast.Call):
            request = (
                isinstance(node.func, ast.Attribute) and node.func.attr in REQUESTS
            )
            for keyword in node.keywords:
                if keyword.arg not in MARKS:
                    continue
                if not isinstance(keyword.value, ast.Constant):
                    computed.append(function)
                elif request and keyword.value.value is MARKS[keyword.arg]:
                    marked.append(function)
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(source), "<module>")
    return marked, computed


def package_marks() -> tuple[dict[tuple[str, str], int], set[tuple[str, str]]]:
    files = sorted(UIDRIVE_DIR.rglob("*.py"))
    assert len(files) > 10, files
    sites: dict[tuple[str, str], int] = {}
    computed: set[tuple[str, str]] = set()
    for path in files:
        name = path.relative_to(UIDRIVE_DIR).as_posix()
        marked, made = marks(path.read_text(encoding="utf-8"))
        for function in marked:
            sites[name, function] = sites.get((name, function), 0) + 1
        computed |= {(name, function) for function in made}
    return sites, computed


def test_every_read_only_request_is_listed() -> None:
    assert package_marks()[0] == READ_ONLY


def test_no_mark_is_computed() -> None:
    assert package_marks()[1] == set()


def test_the_checker_sees_marked_and_computed_requests() -> None:
    source = (
        "def f(self, flag):\n"
        "    self._shell('a', read_only=True)\n"
        "    self._call(send, changing=False)\n"
        "    self._shell_text('b', read_only=False)\n"
        "    self._shell_text('c', read_only=flag)\n"
    )
    assert marks(source) == (["f", "f"], ["f"])
