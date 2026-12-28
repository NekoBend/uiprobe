"""Parts of the checks of which requests through the pin count as reads.

The tests of adbwire and the tests of the tools use them: commands and tables
for the floor of the pin, stand-in mixins, and scanners of a package's source.
This module holds no test.
"""

from __future__ import annotations

import ast
import types
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from adbwire.pin import _PinMixin


# The fixed floor, written out: it holds for every class, whatever it declares.
FIXED = ("input ", "monkey ", "am ")
# A command for each fixed entry, and one for a prefix declared on top.
FIXED_COMMANDS = ("input tap 1 2", "monkey -p pkg 1", "am force-stop pkg")
# The start of stateset's vibrate script, written out. stateset's mixin
# declares it; adbwire's own floor does not hold it.
VIBRATE_SCRIPT_START = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)
EXTRA = "svc power "


def _recording(cls: type[_PinMixin]) -> type[_PinMixin]:
    """`cls` with just enough to see how `_shell_text` calls `_call`."""

    def __init__(self) -> None:  # noqa: N807
        self.calls = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append({"strict": strict, "changing": changing})
        return b""

    return type(
        f"Recording{cls.__name__}", (cls,), {"__init__": __init__, "_call": _call}
    )


def flags_of_marked(device: _PinMixin, *commands: str) -> list[tuple[bool, bool]]:
    """(strict, changing) of each command sent marked read-only."""
    for command in commands:
        device._shell_text(command, read_only=True)
    calls = device.calls  # ty: ignore[missing-attribute]
    return [(call["strict"], call["changing"]) for call in calls]


class _Extra:
    """A sending mixin that declares a prefix the fixed floor does not hold."""

    _CHANGING_PREFIXES: ClassVar[tuple[str, ...]] = (EXTRA,)


class _OtherMixin:
    """Another base whose class hook skips ``super()`` and which sets a floor."""

    _floor = ()

    def __init_subclass__(cls) -> None:
        pass


def writes(name: str, files: Iterable[Path], base: Path) -> set[tuple[str, str]]:
    """Every place in `files` that assigns or deletes `name` (as an attribute,
    a name or through setattr/delattr), as (file named from `base`, enclosing
    class or function)."""
    found: set[tuple[str, str]] = set()
    for path in sorted(files):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        file = path.relative_to(base).as_posix()
        for scope in ast.walk(tree):
            if not isinstance(scope, ast.Module | ast.ClassDef | ast.FunctionDef):
                continue
            where = getattr(scope, "name", "<module>")
            for node in ast.iter_child_nodes(scope):
                for inner in _same_scope(node):
                    if _writes_name(inner, name):
                        found.add((file, where))
    return found


def _same_scope(node: ast.AST) -> list[ast.AST]:
    """`node` and what it holds, down to (not into) a nested class or function."""
    if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
        return []
    nodes = [node]
    for child in ast.iter_child_nodes(node):
        nodes.extend(_same_scope(child))
    return nodes


def _writes_name(node: ast.AST, name: str) -> bool:
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, ast.AugAssign | ast.AnnAssign) and (
        not isinstance(node, ast.AnnAssign) or node.value is not None
    ):
        targets = [node.target]
    elif isinstance(node, ast.Delete):
        targets = list(node.targets)
    elif isinstance(node, ast.NamedExpr):
        targets = [node.target]
    if any(
        (isinstance(t, ast.Attribute) and t.attr == name)
        or (isinstance(t, ast.Name) and t.id == name)
        for target in targets
        for t in ast.walk(target)
    ):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"setattr", "delattr"}
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == name
    )


class _Text(str):
    __slots__ = ()


class _Tuple(tuple):
    __slots__ = ()


MALFORMED = [
    (("",), ValueError),
    (("input ", ""), ValueError),
    ((1,), TypeError),
    ((b"input ",), TypeError),
    ((None,), TypeError),
    ((_Text("input "),), TypeError),
    ("input ", TypeError),  # a str, not a tuple of them
    (["input "], TypeError),
    (_Tuple(("input ",)), TypeError),  # a tuple subclass
    (None, TypeError),
    (types.DynamicClassAttribute(lambda _: ()), TypeError),  # a descriptor
    (property(lambda _: ()), TypeError),
]


# (command, marked read-only, counts as changing)
RULE = [
    ("dumpsys window", True, False),
    ("dumpsys window", False, True),  # unmarked: counts as changing
    ("rm -f /data/local/tmp/x", False, True),
    ("input tap 1 2", True, True),  # the floor wins over the mark
    ("am force-stop pkg", True, True),
    ("monkey -p pkg 1", True, True),
    (VIBRATE_SCRIPT_START + "x", True, False),  # stateset's script: not here
    ("input", True, False),  # the usage text: no space, a read
    (EXTRA + "off", True, False),  # declared nowhere here
]


class _Odd(str):
    """A command whose `startswith` answers no for every tuple."""

    __slots__ = ()

    def startswith(self, *args: object) -> bool:  # noqa: ARG002
        return False


def _marked(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg == "read_only" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is True
        if keyword.arg == "changing" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is False
    return False


def read_only_sites(files: Iterable[Path], base: Path) -> dict[tuple[str, str], int]:
    """(file named from `base`, enclosing function): how many requests through
    `_shell`, `_shell_text` or `_call` it marks read-only."""
    found: dict[tuple[str, str], int] = {}
    for path in sorted(files):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"_shell", "_shell_text", "_call"}
                    and _marked(node)
                ):
                    key = (path.relative_to(base).as_posix(), function.name)
                    found[key] = found.get(key, 0) + 1
    return found


def computed_marks(files: Iterable[Path], base: Path) -> set[tuple[str, str, str]]:
    """(file named from `base`, enclosing function, keyword) of every
    ``read_only`` or ``changing`` argument that is not a literal."""
    computed = set()
    for path in sorted(files):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg in {"read_only", "changing"} and not isinstance(
                        keyword.value, ast.Constant
                    ):
                        computed.add(
                            (
                                path.relative_to(base).as_posix(),
                                function.name,
                                keyword.arg,
                            )
                        )
    return computed
