"""Which requests of uidrive through the pin are marked as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``). `READ_ONLY` lists every place in
src/uidrive that marks a request read-only, so a new one has to be added here
on purpose, and no mark is computed. A request that unpacks a literal
dict is read like its keywords; any other unpacking, and a request method that
is taken without being called, could hide a mark, so both count as computed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import uidrive

UIDRIVE_DIR = Path(uidrive.__file__).parent

# (file under the package, enclosing function): how many marked requests
READ_ONLY = {
    ("input.py", "scroll_display"): 1,
    ("input.py", "_wheel_supported"): 1,
}

REQUESTS = frozenset({"_shell", "_shell_text", "_call"})
MARKS = {"read_only": True, "changing": False}


def arguments(call: ast.Call) -> list[tuple[str | None, ast.expr]]:
    """Return the keyword arguments of `call`, a literal dict unpacked with
    ``**`` taken apart. The name is None where it cannot be told."""
    found: list[tuple[str | None, ast.expr]] = []
    for keyword in call.keywords:
        value = keyword.value
        if keyword.arg is None and isinstance(value, ast.Dict):
            for key, item in zip(value.keys, value.values, strict=True):
                literal = isinstance(key, ast.Constant) and isinstance(key.value, str)
                found.append((key.value if literal else None, item))
        else:
            found.append((keyword.arg, value))
    return found


def marks(source: str) -> tuple[list[str], list[str]]:
    """Return the enclosing function of each request that `source` marks
    read-only, and of each mark that is not, or may not be, a boolean literal."""
    marked: list[str] = []
    computed: list[str] = []
    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        if (
            isinstance(node, ast.Attribute)
            and node.attr in REQUESTS
            and id(node) not in called
        ):
            computed.append(function)  # taken without a call: used under another name
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and any(
                isinstance(arg, ast.Constant) and arg.value in REQUESTS
                for arg in node.args[1:2]
            )
        ):
            computed.append(function)  # the same, by its name
        if isinstance(node, ast.Call):
            request = (
                isinstance(node.func, ast.Attribute) and node.func.attr in REQUESTS
            )
            for name, value in arguments(node):
                if name is None:
                    if request:
                        computed.append(function)
                elif name not in MARKS:
                    continue
                elif not isinstance(value, ast.Constant) or (
                    request and not isinstance(value.value, bool)
                ):
                    # In a request another literal, such as 1, would count by its
                    # truth value.
                    computed.append(function)
                elif request and value.value is MARKS[name]:
                    marked.append(function)
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "<module>")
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


def test_a_literal_in_another_call_is_no_mark() -> None:
    source = "def f(parser):\n    parser.set_defaults(read_only=None)\n"
    assert marks(source) == ([], [])


def test_the_checker_sees_marked_and_computed_requests() -> None:
    source = (
        "def f(self, flag):\n"
        "    self._shell('a', read_only=True)\n"
        "    self._call(send, changing=False)\n"
        "    self._shell_text('b', read_only=False)\n"
        "    self._shell_text('c', read_only=flag)\n"
    )
    assert marks(source) == (["f", "f"], ["f"])


@pytest.mark.parametrize(
    ("unpacked", "expected"),
    [
        ('{"read_only": flag}', ([], ["f"])),
        ('{"read_only": True}', (["f"], [])),
        ('{"changing": False}', (["f"], [])),
        ('{"read_only": 1}', ([], ["f"])),
        ('{"read_only": "False"}', ([], ["f"])),
        ('{"timeout": 1}', ([], [])),
        ("{**options}", ([], ["f"])),
        ("{name: True}", ([], ["f"])),
        ("dict(changing=False)", ([], ["f"])),
        ("options", ([], ["f"])),
    ],
)
def test_the_checker_looks_into_unpacked_arguments(
    unpacked: str, expected: tuple[list[str], list[str]]
) -> None:
    for request in ("_shell", "_shell_text", "_call"):
        source = f"def f(self):\n    self.{request}('a', **{unpacked})\n"
        assert marks(source) == expected, request


@pytest.mark.parametrize("request_name", sorted(REQUESTS))
@pytest.mark.parametrize("taken", ["self.{}", "getattr(self, '{}', None)"])
def test_the_checker_sees_a_request_method_under_another_name(
    taken: str, request_name: str
) -> None:
    send = taken.format(request_name)
    source = f"def f(self):\n    send = {send}\n    send('a', read_only=True)\n"
    assert marks(source) == ([], ["f"])
