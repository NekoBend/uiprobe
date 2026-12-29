"""Which requests of stateset through the pin are marked as reads.

Every request through the pin counts as one that changes the device unless the
caller marks it read-only (`_shell` and `_shell_text` with ``read_only=True``,
`_call` with ``changing=False``). `READ_ONLY` lists every place in
src/stateset that marks a request read-only (there is none), so a new one has to
be added here on purpose. A mark that is not written as True or False, any ``**``
in a request, and a request method that is taken without being called could hide
one, so none of these may stand in the source.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import stateset
from tests.adbwire.request_checks import computed_marks, read_only_sites

STATESET_DIR = Path(stateset.__file__).parent

# (file under the package, enclosing function): how many marked requests.
# stateset marks none: every request it sends counts as one that changes the
# device.
READ_ONLY: dict[tuple[str, str], int] = {}

REQUESTS = frozenset({"_shell", "_shell_text", "_call"})


def package_files() -> list[Path]:
    files = sorted(STATESET_DIR.rglob("*.py"))
    assert len(files) > 8, files
    return files


def taken(source: str) -> list[int]:
    """Return the lines that take a request method without calling it at once.

    It could then send under another name, where a mark is not seen."""
    tree = ast.parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Attribute)
            and node.attr in REQUESTS
            and id(node) not in called
        )
        or (isinstance(node, ast.Constant) and node.value in REQUESTS)
    )


def test_the_requests_of_the_package_are_seen() -> None:
    # With no mark to find, show that there are requests to look at: the
    # stop, the start, the vibrate script, and the helper's push, start and
    # clean-up.
    calls = [
        node.func.attr
        for path in STATESET_DIR.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in REQUESTS
    ]
    assert sorted(calls) == ["_call"] * 3 + ["_shell_text"] * 3


def test_every_read_only_request_is_listed() -> None:
    assert read_only_sites(package_files(), STATESET_DIR) == READ_ONLY


def test_no_mark_is_computed() -> None:
    assert computed_marks(package_files(), STATESET_DIR) == {}


def test_no_request_method_is_taken_without_a_call() -> None:
    for path in package_files():
        assert taken(path.read_text(encoding="utf-8")) == [], path.name


@pytest.mark.parametrize(
    ("request_code", "marked", "computed"),
    [
        ("self._shell('a', read_only=True)", 1, 0),
        ("self._call(send, changing=False)", 1, 0),
        ("self._shell_text('a', read_only=False)", 0, 0),
        ("self._shell_text('a', read_only=flag)", 0, 1),
        ("self._shell_text('a', **{'read_only': True})", 0, 1),
        ("self._shell_text('a', **{'timeout': 1})", 0, 1),
        ("self._shell_text('a', **options)", 0, 1),
    ],
)
def test_a_mark_added_to_the_source_is_found(
    request_code: str, marked: int, computed: int, tmp_path: Path
) -> None:
    source = (STATESET_DIR / "apps.py").read_text(encoding="utf-8")
    copy = tmp_path / "apps.py"
    copy.write_text(f"{source}\n\ndef added(): {request_code}\n", encoding="utf-8")
    assert sum(read_only_sites([copy], tmp_path).values()) == marked
    assert sum(computed_marks([copy], tmp_path).values()) == computed


@pytest.mark.parametrize("name", sorted(REQUESTS))
@pytest.mark.parametrize("form", ["self.{}", "getattr(self, '{}', None)"])
def test_a_request_method_under_another_name_is_found(form: str, name: str) -> None:
    assert taken(f"def f(self):\n    send = {form.format(name)}\n") == [2]
    assert taken(f"def f(self):\n    self.{name}('a')\n") == []
