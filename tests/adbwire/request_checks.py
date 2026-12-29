# Copied from NekoBend/adbwire, tests/request_checks.py, commit b29265aca871b58a40096a20645eb40c4e8bb90f.
"""Parts of the checks of which requests through the pin count as reads.

The tests of adbwire and the tests of the tools use them: commands and tables
for the floor of the pin, stand-in mixins, and scanners of a package's source.
This module holds no test.
"""

from __future__ import annotations

import ast
import types
from collections import Counter
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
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
# Calls that write or delete the name that they are given.
_WRITERS = {
    "setattr",
    "delattr",
    "__setattr__",
    "__delattr__",
    "__setitem__",
    "__delitem__",
    "setdefault",
    "pop",
    "update",
}
# What has a scope of its own, and a name for it.
_NAMED_SCOPES = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef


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
    """Every place in `files` that binds or deletes `name`, as (file named from
    `base`, scope): as an attribute or a name, as a function or class, as a key
    (``vars(x)["name"] = 1``), in a call of `_WRITERS` or in ``x.__dict__ |= ...``.

    The last two count when the name stands anywhere in them as a string or a
    keyword, so also as a mere value: better one place too many than one too
    few. A name that is put together or passed on is not found, and a parameter
    of that name is no write.
    """
    found = set()
    for file, scope, nodes in _scopes(files, base):
        # ``x._floor: int`` without a value stores nothing.
        bare = {
            node.target
            for node in nodes
            if isinstance(node, ast.AnnAssign) and node.value is None
        }
        if any(node not in bare and _writes_name(node, name) for node in nodes):
            found.add((file, scope))
    return found


def _scopes(
    files: Iterable[Path], base: Path
) -> Iterator[tuple[str, str, list[ast.AST]]]:
    """(file named from `base`, scope, the nodes of its own) for the module and
    every class and function in `files`.

    A scope is named with those around it, such as ``Class.method``. A node is
    in one scope only: the decorators, defaults and bases of a class or function
    are in the one around it, and a lambda has no scope of its own. Definitions
    of one name in one scope, such as a property and its setter, share the name.
    """
    for path in sorted(files):
        file = path.relative_to(base).as_posix()
        tree = ast.parse(path.read_bytes())
        waiting: list[tuple[str, list[ast.stmt]]] = [("", tree.body)]
        while waiting:
            scope, body = waiting.pop()
            nodes: list[ast.AST] = []
            todo: list[ast.AST] = list(body)
            while todo:
                node = todo.pop()
                children = list(ast.iter_child_nodes(node))
                if isinstance(node, _NAMED_SCOPES):
                    waiting.append((f"{scope}.{node.name}".lstrip("."), node.body))
                    children = [child for child in children if child not in node.body]
                nodes.append(node)
                todo.extend(children)
            yield file, scope or "<module>", nodes


def _writes_name(node: ast.AST, name: str) -> bool:
    if isinstance(node, ast.Attribute | ast.Name | ast.Subscript):
        return isinstance(node.ctx, ast.Store | ast.Del) and _own_name(node) == name
    if (isinstance(node, ast.Call) and _own_name(node.func) in _WRITERS) or (
        isinstance(node, ast.AugAssign) and isinstance(node.op, ast.BitOr)
    ):
        return any(
            (isinstance(inner, ast.Constant) and inner.value == name)
            or (isinstance(inner, ast.keyword) and inner.arg == name)
            for inner in ast.walk(node)
        )
    if isinstance(node, ast.alias):  # ``import a.b`` binds a
        return (node.asname or node.name.partition(".")[0]) == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    return (
        isinstance(
            node, _NAMED_SCOPES | ast.MatchAs | ast.MatchStar | ast.ExceptHandler
        )
        and node.name == name
    )


def _own_name(node: ast.expr) -> object:
    """The last name in `node`: b in ``a.b``, "b" in ``a["b"]``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return node.slice.value
    return node.id if isinstance(node, ast.Name) else None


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


def _requests(nodes: Iterable[ast.AST]) -> Iterator[ast.Call]:
    """The calls of a method named `_shell`, `_shell_text` or `_call`.

    They are known by that name alone: one that goes through another name, such
    as ``send = device._shell``, is not found.
    """
    for node in nodes:
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"_shell", "_shell_text", "_call"}
        ):
            yield node


def _literal(value: ast.expr) -> bool | None:
    """True or False when `value` is written so; the pin also takes 1 or ""."""
    if isinstance(value, ast.Constant) and isinstance(value.value, bool):
        return value.value
    return None


def _marked(call: ast.Call) -> bool:
    return any(
        (keyword.arg == "read_only" and _literal(keyword.value) is True)
        or (keyword.arg == "changing" and _literal(keyword.value) is False)
        for keyword in call.keywords
    )


def read_only_sites(files: Iterable[Path], base: Path) -> dict[tuple[str, str], int]:
    """(file named from `base`, scope): how many requests it marks read-only."""
    return Counter(
        (file, scope)
        for file, scope, nodes in _scopes(files, base)
        for call in _requests(nodes)
        if _marked(call)
    )


def computed_marks(
    files: Iterable[Path], base: Path
) -> dict[tuple[str, str, str], int]:
    """(file named from `base`, scope, keyword): how many ``read_only`` and
    ``changing`` arguments of requests are not written as True or False. Each
    ``**`` in a request counts as the keyword ``**``: what is behind it is never
    read."""
    return Counter(
        (file, scope, keyword.arg or "**")
        for file, scope, nodes in _scopes(files, base)
        for call in _requests(nodes)
        for keyword in call.keywords
        if keyword.arg is None
        or (
            keyword.arg in {"read_only", "changing"} and _literal(keyword.value) is None
        )
    )
