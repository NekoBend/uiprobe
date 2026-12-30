"""uiprobe sends reads only: every request in its source is on a written list.

tests/data/requests.toml (`REQUESTS`) holds each place in src/uiprobe that lets
something out, as it stands in the source: the whole call, and where each name in it
comes from. That is what the function binds to the name, the value of a constant, or
the full name of what is imported. Each row says why the request is a read. The scan
(`scan`) and the list have to be equal, so a request that is new, changed or there
once more fails until its row is written.

One row is no read: `CLEAN_UP`, the attempt to remove the folder that the same dump
made and the one file that uiautomator wrote in it, by their exact paths. That folder
with its file is the one thing uiprobe writes on a device.

What counts as a place that lets something out:

* a call of a method of `SENDERS`: the three ways through the pin (`_shell`,
  `_shell_text`, `_call`), a method of adbwire's client, and the client itself
  (`_client`). What a callback given to `_call` does is part of that call's text;
* a call through `select`, the module of adbwire that lists the devices;
* a call of a private function of uiprobe that puts a parameter into its request
  (`_run_uiautomator(path)`), found by the scan itself. A public method ends this:
  its parameter is the caller's, and its row shows how it is checked.

It fails closed (`problems`): such a name anywhere else is a problem (held in a
variable, passed on, defined again, imported under another name, written as a
string), and so is reading an attribute by a name that is not a literal or through
a namespace, but for the places in `REFLECTION`, and any name of adbwire that is not
in `ADBWIRE_NAMES`.

What it cannot see: what adbwire itself sends for a listing (also the one that gives
the candidates when a `Device` is made) or for the proof of a pinned device
(`test_the_routes_of_adbwire_are_these` notices a new way to its client), whether an
argument is checked before or after the request (for `package_uid()` a test in
tests/device/test_readers.py looks at that), under which condition a request is sent
or a part is added to a command (`if display is not None:`), how `quote_args` and
the parsers work inside, a name that is changed from outside while uiprobe runs, a
value that a function changes through another name for it, and whether a command that
is listed as a read is one on every device. Sockets, other programs and imports by
name are refused in tests/test_offline_guard.py. A `Device` still has the private ways
to send any command, for the tools built on it.

`test_only_known_commands_arrive` looks from the other side: what the fake device
receives from every command of uiprobe and every public method of `Device`.
"""

from __future__ import annotations

import ast
import builtins
import importlib
import inspect
import re
import tomllib
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

import adbwire
import uiprobe
import uiprobe.cli
from adbwire.adb import AdbClient
from tests.adbwire.request_checks import _marked
from tests.device.test_displays import ID_A, ID_ALL, make
from tests.fake_device import PNG, El, FakeAndroid, Screen
from uiprobe import Device
from uiprobe.device.screen import MULTIPLE_DISPLAYS_WARNING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

SRC = Path(uiprobe.__file__).parent.parent

# --- the names that are watched ---

THROUGH_THE_PIN = frozenset({"_shell", "_shell_text", "_call"})
# The methods of adbwire's pin and state that use the client (or call one that does)
# for a listing or a proof. uiprobe calls none of the private ones.
ROUTES = frozenset(
    {
        "__init__",
        "_candidate",
        "_check_listed",
        "_first_proof",
        "_identity_through",
        "_shell_text",
        "pin_transport",
    }
)
# Every method of the client but `devices`, which only lists, and is a name of
# uiprobe's own too: the client is reached through `_client` alone.
CLIENT = frozenset(
    name
    for name, value in vars(AdbClient).items()
    if callable(value) and not name.startswith("__") and name != "devices"
)
SENDERS = (
    THROUGH_THE_PIN
    | CLIENT
    | {"_client", "_pin", "_repin"}
    | (ROUTES - {"__init__", "pin_transport"})
)
LISTING = "select"  # the module adbwire.select, as uiprobe imports it

# Every name of adbwire that uiprobe imports. None but `select` and `select_device`,
# which list the devices, and `_PinMixin`, whose senders are watched, sends anything.
ADBWIRE_NAMES = frozenset(
    {
        "adbwire._json.dumps",
        "adbwire.adb.DeviceInfo",
        "adbwire.adb.ascii_int",
        "adbwire.adb.quote_args",
        "adbwire.failure.EXIT_MARKER",
        "adbwire.failure._EXIT_SUFFIX",
        "adbwire.failure._escaped_line",
        "adbwire.failure._lines",
        "adbwire.packagename.MAX_PACKAGE_LENGTH",
        "adbwire.packagename.PACKAGE_PATTERN",
        "adbwire.packagename.check_package",
        "adbwire.pin._PinMixin",
        "adbwire.select",
        "adbwire.select.DeviceDetails",
        "adbwire.select.DeviceIdentity",
        "adbwire.select.IDENTITY_COMMAND",
        "adbwire.select._OPTIONAL_ERRORS",
        "adbwire.select._parse_identity",
        "adbwire.select.select_device",
        "adbwire.state._DeviceState",
    }
)
# Ways to an attribute or a name that is not written in the source.
REFLECTIVE = frozenset(
    {
        "__dict__",
        "__getattr__",
        "__getattribute__",
        "attrgetter",
        "delattr",
        "eval",
        "exec",
        "getattr",
        "globals",
        "locals",
        "methodcaller",
        "setattr",
        "vars",
    }
)
# The one place where the name read is no literal: `find` reads the text, the id or
# the description of an element.
REFLECTION = frozenset({("uiprobe/model.py", "getattr(element, field)")})


# --- the scan ---


class Request(NamedTuple):
    """One place that lets something out, as it stands in the source."""

    file: str
    scope: str
    call: str
    names: tuple[str, ...]  # where each name in the call comes from


class Function(NamedTuple):
    file: str
    module: str
    scope: str
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Module


def _functions(files: Iterable[Path], base: Path) -> Iterator[Function]:
    """Each module, and each function that is in no other function."""
    for path in sorted(files):
        file = path.relative_to(base).as_posix()
        module = file.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        tree = ast.parse(path.read_bytes())
        yield Function(file, module, "<module>", tree)
        waiting: list[tuple[str, ast.AST]] = [("", tree)]
        while waiting:
            scope, holder = waiting.pop()
            for node in ast.iter_child_nodes(holder):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    name = f"{scope}.{node.name}".lstrip(".")
                    yield Function(file, module, name, node)
                elif isinstance(node, ast.ClassDef):
                    waiting.append((f"{scope}.{node.name}".lstrip("."), node))
                else:
                    waiting.append((scope, node))


def _own_nodes(function: Function) -> Iterator[ast.AST]:
    """The nodes of a function with those of the functions in it, or those of a
    module outside every function."""
    todo: list[ast.AST] = [function.node]
    while todo:
        node = todo.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(function.node, ast.Module) and isinstance(
                child, ast.FunctionDef | ast.AsyncFunctionDef
            ):
                # Its decorators and defaults run in the module.
                todo += [*child.decorator_list, *child.args.defaults]
                todo += [default for default in child.args.kw_defaults if default]
            else:
                todo.append(child)


def _called(node: ast.AST) -> str | None:
    """The last name of what `node` calls, when it is a call."""
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return node.func.id if isinstance(node.func, ast.Name) else None


def _is_request(node: ast.AST, senders: frozenset[str]) -> bool:
    if _called(node) in senders:
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == LISTING
    )


def _outermost(
    function: Function, senders: frozenset[str]
) -> list[tuple[ast.Call, set[ast.AST]]]:
    """The requests of a function that are in no other request, each with all its
    nodes."""
    calls = [node for node in _own_nodes(function) if _is_request(node, senders)]
    inside = {inner for call in calls for inner in ast.walk(call) if inner is not call}
    return [
        (call, set(ast.walk(call)))
        for call in calls
        if isinstance(call, ast.Call) and call not in inside
    ]


def _parameters(function: Function) -> dict[str, str]:
    """The parameters of a function, each with how it is listed: its default is what a
    caller sends who does not give it. A default with a name in it could change its
    value elsewhere, so it is marked, and no row may hold the mark."""
    if isinstance(function.node, ast.Module):
        return {}
    given = function.node.args
    placed = [*given.posonlyargs, *given.args]
    defaults: dict[str, ast.expr | None] = {argument.arg: None for argument in placed}
    late = placed[len(placed) - len(given.defaults) :]
    defaults |= {a.arg: d for a, d in zip(late, given.defaults, strict=True)}
    named = zip(given.kwonlyargs, given.kw_defaults, strict=True)
    defaults |= {argument.arg: default for argument, default in named}
    defaults |= {a.arg: None for a in (given.vararg, given.kwarg) if a is not None}
    listed = {}
    for name, default in defaults.items():
        text = f"{name}: parameter"
        if default is not None:
            text += f", by default {ast.unparse(default)}"
            if any(isinstance(node, ast.Name) for node in ast.walk(default)):
                text += NOT_WRITTEN_OUT
        listed[name] = text
    return {name: text for name, text in listed.items() if name not in {"self", "cls"}}


NOT_WRITTEN_OUT = " (NOT WRITTEN OUT)"


def _binds(statement: ast.stmt, name: str) -> bool:
    """Whether `statement` binds or deletes `name`, or sets an item in it."""
    for node in ast.walk(statement):
        if isinstance(node, ast.Name):
            hit = node.id == name and not isinstance(node.ctx, ast.Load)
        elif isinstance(node, ast.Subscript | ast.Attribute):
            hit = not isinstance(node.ctx, ast.Load) and any(
                isinstance(n, ast.Name) and n.id == name for n in ast.walk(node.value)
            )
        elif isinstance(node, ast.Global | ast.Nonlocal):
            hit = name in node.names
        elif isinstance(node, ast.alias):
            hit = (node.asname or node.name.partition(".")[0]) == name
        elif isinstance(node, ast.MatchMapping):
            hit = node.rest == name
        else:
            kinds = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
            kinds |= ast.ExceptHandler | ast.MatchAs | ast.MatchStar
            hit = isinstance(node, kinds) and node.name == name
        if hit:
            return True
    return False


def _hands_on(statement: ast.stmt, name: str, requests: set[str]) -> bool:
    """Whether `statement` calls a method on `name` or gives it to a call, which may
    change what it holds. A request (`requests`, as texts) has a row of its own."""
    todo: list[ast.AST] = [statement]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Call):
            if ast.unparse(node) in requests:
                continue
            given = [*node.args, *(keyword.value for keyword in node.keywords)]
            if isinstance(node.func, ast.Attribute):
                given.append(node.func.value)
            if any(isinstance(g, ast.Name) and g.id == name for g in given):
                return True
        todo += ast.iter_child_nodes(node)
    return False


def _adds_to(statement: ast.stmt, name: str) -> bool:
    """Whether `statement` calls a method of `name`, as ``name.append(value)`` does:
    what is given to it may become a part of the request."""
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == name
        for node in ast.walk(statement)
    )


def _statement_text(statement: ast.stmt) -> str:
    """The text of a statement; of one that holds others, only its first line."""
    text = ast.unparse(statement)
    if isinstance(statement, ast.For | ast.AsyncFor | ast.With | ast.AsyncWith):
        return text.partition("\n")[0]
    return text


def _statements(function: Function) -> Iterator[ast.stmt]:
    """The statements of a function, those that hold others only for what they bind
    themselves."""
    for node in _own_nodes(function):
        if not isinstance(node, ast.stmt) or node is function.node:
            continue
        if isinstance(node, ast.If | ast.While):
            yield ast.copy_location(ast.Expr(node.test), node)
            continue
        if isinstance(node, ast.Match):
            # A pattern binds names too: the cases stay, without what is in them.
            cases = [
                ast.match_case(case.pattern, case.guard, [ast.Pass()])
                for case in node.cases
            ]
            yield ast.copy_location(ast.Match(node.subject, cases), node)
            continue
        if isinstance(node, ast.Try):
            continue
        if isinstance(node, ast.For | ast.AsyncFor | ast.With | ast.AsyncWith):
            head = ast.parse(ast.unparse(node)).body[0]
            assert isinstance(head, ast.For | ast.AsyncFor | ast.With | ast.AsyncWith)
            head.body = [ast.Pass()]
            yield ast.copy_location(head, node)
            continue
        yield node


def _outer_name(function: Function, name: str) -> str:
    """Where a name that the function does not bind comes from: the value of a
    constant, or the full name of a function, a class or a module."""
    if hasattr(builtins, name):
        return f"{name}: built in"
    try:
        value = getattr(importlib.import_module(function.module), name)
    except (ImportError, AttributeError):
        return f"{name}: not known"
    if isinstance(value, str | bytes | int | float | tuple):
        return f"{name} = {value!r}"
    if inspect.ismodule(value):
        return f"{name}: module {value.__name__}"
    if inspect.isfunction(value) or inspect.isclass(value):
        return f"{name}: {value.__module__}.{value.__qualname__}"
    return f"{name}: a {type(value).__name__}"


def _origins(
    function: Function, call: ast.Call, senders: frozenset[str]
) -> tuple[tuple[str, ...], bool]:
    """Where the names in `call` come from, and whether a parameter of the function
    is among them."""
    inner = {
        argument.arg
        for node in ast.walk(call)
        if isinstance(node, ast.Lambda)
        for argument in ast.walk(node.args)
        if isinstance(argument, ast.arg)
    }
    requests = {ast.unparse(c) for c, _ in _outermost(function, senders)}
    # A name of a module is bound in the module: its value says it.
    statements = [] if isinstance(function.node, ast.Module) else _statements(function)
    statements = sorted(statements, key=lambda s: (s.lineno, s.col_offset))
    parameters, given = _parameters(function), False
    found: list[str] = []
    todo = [n.id for n in ast.walk(call) if isinstance(n, ast.Name)]
    seen = {"self", "cls", *inner}
    while todo:
        name = todo.pop(0)
        if name in seen:
            continue
        seen.add(name)
        binding = [s for s in statements if _binds(s, name)]
        handing = [s for s in statements if _hands_on(s, name, requests)]
        if name in parameters:
            found.append(parameters[name])
            given = True
        elif not binding:
            found.append(_outer_name(function, name))
            continue
        for statement in statements:
            if statement not in binding and statement not in handing:
                continue
            text = _statement_text(statement)
            if text not in found:
                found.append(text)
            if statement in binding or _adds_to(statement, name):
                todo += [n.id for n in ast.walk(statement) if isinstance(n, ast.Name)]
    return tuple(found), given


def scan(files: Iterable[Path], base: Path) -> tuple[list[Request], frozenset[str]]:
    """Every request in `files`, and the names that count as sending one."""
    functions = list(_functions(files, base))
    senders = SENDERS
    while True:
        rows, more = [], set()
        for function in functions:
            for call, _ in _outermost(function, senders):
                names, given = _origins(function, call, senders)
                rows.append(
                    Request(function.file, function.scope, ast.unparse(call), names)
                )
                own = function.scope.rpartition(".")[2]
                if given and own.startswith("_") and not own.startswith("__"):
                    more.add(own)
        if more <= senders:
            return rows, senders
        senders |= more


def _is_stub(node: ast.AST) -> bool:
    """A declaration for the type checker: ``def f(self) -> int: ...``."""
    return isinstance(node, ast.FunctionDef) and ast.unparse(node.body[-1]) == "..."


def _mention(node: ast.AST, watched: frozenset[str]) -> str | None:
    """The watched name that `node` itself holds, however it is written."""
    names: list[str] = []
    if isinstance(node, ast.Attribute):
        names = [node.attr]
    elif isinstance(node, ast.Name):
        names = [node.id]
    elif isinstance(node, ast.alias):
        names = [*node.name.split("."), node.asname or ""]
    elif isinstance(node, ast.keyword | ast.arg):
        names = [node.arg or ""]
    elif isinstance(node, ast.MatchClass):
        names = list(node.kwd_attrs)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        if all(part.isidentifier() for part in node.value.split(".")):
            names = node.value.split(".")
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        names = [node.name]
    return next((name for name in names if name in watched), None)


def problems(files: Iterable[Path], base: Path) -> list[str]:
    """Every mention of a sender outside a request, every attribute that is reached
    without its name in the source, and every name of adbwire that is not listed."""
    files = list(files)
    _, senders = scan(files, base)
    watched = senders | {LISTING}
    forwarders = senders - SENDERS
    found = []
    for function in _functions(files, base):
        inside = {n for _, nodes in _outermost(function, senders) for n in nodes}
        for node in _own_nodes(function):
            where = f"{function.file}, {function.scope}"
            line = getattr(node, "lineno", 0)
            if isinstance(node, ast.ImportFrom | ast.Import):
                found += [f"{where}: {text}" for text in _import_problems(node)]
                continue
            if isinstance(node, ast.alias):
                continue  # judged with its import
            text = ast.unparse(node) if isinstance(node, ast.expr) else ""
            name = _mention(node, REFLECTIVE)
            if name is not None and not _is_harmless(node, function, watched):
                found.append(f"{where}, line {line}: {name}")
            name = _mention(node, watched)
            if name is None or node in inside:
                continue
            if node is function.node and (name in forwarders or _is_stub(node)):
                continue  # its own definition
            found.append(f"{where}, line {line}: {name} in {text or 'a definition'}")
    return found


def _import_problems(node: ast.Import | ast.ImportFrom) -> list[str]:
    source = getattr(node, "module", None) or ""
    found = []
    for alias in node.names:
        path = f"{source}.{alias.name}".lstrip(".")
        if path.split(".")[0] != "adbwire":
            if _mention(alias, SENDERS | REFLECTIVE | {LISTING}):
                found.append(f"imports {path}")
        elif path not in ADBWIRE_NAMES and not path.startswith("adbwire.errors."):
            found.append(f"imports {path}")
        elif alias.asname is not None and source != "adbwire.errors":
            found.append(f"imports {path} as {alias.asname}")
    return found


def _is_harmless(node: ast.AST, function: Function, watched: frozenset[str]) -> bool:
    """Whether a reflective name is `getattr` with a literal name that is not
    watched, or one of `REFLECTION`."""
    for call in _own_nodes(function):
        if isinstance(call, ast.Call) and call.func is node:
            if (function.file, ast.unparse(call)) in REFLECTION:
                return True
            name = call.args[1] if len(call.args) > 1 else None
            return (
                isinstance(node, ast.Name)
                and node.id == "getattr"
                and isinstance(name, ast.Constant)
                and name.value not in watched | REFLECTIVE
            )
    return False


# --- the list ---


def _rows() -> list[tuple[Request, str, bool]]:
    """Each row of the list: the request, why it is a read, and whether it is the one
    that changes something."""
    text = (Path(__file__).parent / "data" / "requests.toml").read_bytes().decode()
    return [
        (
            Request(
                row["file"], row["scope"], row["call"], tuple(row.get("names", ()))
            ),
            row["why"],
            row.get("changes", False),
        )
        for row in tomllib.loads(text)["request"]
    ]


REQUESTS = tuple((request, why) for request, why, _ in _rows())
# A dump tries to remove the one file in its own folder and then the folder, whose
# name nothing else has, also when the dump failed. It may not get wider.
CLEAN_UP = Request(
    "uiprobe/device/reads.py",
    "_ReadsMixin._dump_xml",
    "self._shell(quote_args('rm', '-f', path) + '; ' + quote_args('rmdir', folder),"
    " read_only=True)",
    (
        "quote_args: adbwire.adb.quote_args",
        "folder = f'{DUMP_DIRECTORY}/uiprobe-{secrets.token_hex(8)}'",
        "path = f'{folder}/screen.xml'",
        "DUMP_DIRECTORY = '/data/local/tmp'",
        "secrets: module secrets",
    ),
)

# The functions of uiprobe itself that a row may name. How they work inside is not
# seen, so none may put a command together.
OWN_FUNCTIONS = frozenset(
    {
        # Gives the id of a display out of what `dumpsys display` printed.
        "uiprobe.device.displays.parse_active_display",
        "uiprobe.device.screen._launcher_component",
        "uiprobe.packageuid.parse_package_uid",
    }
)


def _is_written_out(request: Request) -> bool:
    return not any(NOT_WRITTEN_OUT in name for name in request.names)


def _same_form(request: Request) -> Request:
    """`request` with its texts as this version of Python writes them."""

    def form(text: str) -> str:
        try:
            return ast.unparse(ast.parse(text))
        except SyntaxError:
            return text

    return request._replace(
        call=form(request.call), names=tuple(form(name) for name in request.names)
    )


def failures(files: Iterable[Path], base: Path, *, part: bool = False) -> list[str]:
    """Everything in `files` that the list does not hold, everything on the list that
    is not there, and what cannot be followed. Of a `part` of the source only the
    rows for these files have to be there."""
    files = list(files)
    names = {r.file for r, _ in REQUESTS}
    if part:
        names = {path.relative_to(base).as_posix() for path in files}
    found = Counter(_same_form(row) for row in scan(files, base)[0])
    listed = Counter(_same_form(r) for r, _ in REQUESTS if r.file in names)
    return [
        *(f"not listed: {row}" for row in (found - listed).elements()),
        *(f"not there: {row}" for row in (listed - found).elements()),
        *problems(files, base),
    ]


def _source() -> list[Path]:
    files = sorted((SRC / "uiprobe").rglob("*.py"))
    assert len(files) > 20
    return files


def test_every_request_in_the_source_is_listed() -> None:
    assert failures(_source(), SRC) == []
    assert {request.file for request, _ in REQUESTS} == {
        "uiprobe/device/foreground.py",
        "uiprobe/device/listing.py",
        "uiprobe/device/reads.py",
        "uiprobe/device/screen.py",
    }


def test_every_row_is_marked_as_a_read_and_says_why() -> None:
    for request, why in REQUESTS:
        assert why, request
        assert _is_written_out(request), request
        call = ast.parse(request.call, mode="eval").body
        assert isinstance(call, ast.Call)
        if _called(call) in THROUGH_THE_PIN:
            assert _marked(call), request
        own = {found[1] for n in request.names if (found := _OWN.search(n))}
        assert own <= OWN_FUNCTIONS, request


_OWN = re.compile(r"^\w+: (uiprobe\..+)")


def _rows_with(word: str) -> list[Request]:
    """The rows that hold a word that fits the pattern `word`."""
    word = rf"\b(?:{word})\b"
    return [r for r, _ in REQUESTS if re.search(word, " ".join([r.call, *r.names]))]


def test_one_row_removes_one_file_and_its_folder() -> None:
    # `rm` and `rmdir` stand in no other row, in no spelling of their own words.
    assert _rows_with("rm|rmdir") == [CLEAN_UP]
    call = _same_form(CLEAN_UP).call
    assert re.findall(r"\b(?:rm|rmdir)\b", call) == ["rm", "rmdir"]
    assert [request for request, _, changes in _rows() if changes] == [CLEAN_UP]


def test_one_row_makes_one_folder() -> None:
    [row] = _rows_with("mkdir")
    assert row.scope == "_ReadsMixin._run_uiautomator"
    assert "quote_args('mkdir', '-m', '700', folder) + ' && ' + " in row.call


def test_the_routes_of_adbwire_are_these() -> None:
    # A newer adbwire with another way to its client has to be looked at.
    found = set()
    for name in ("pin.py", "state.py"):
        tree = ast.parse((Path(adbwire.__file__).parent / name).read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and any(
                isinstance(inner, ast.Attribute) and inner.attr == "_client"
                for inner in ast.walk(node)
            ):
                found.add(node.name)
    assert found == ROUTES
    assert {"shell", "exec_out", "open_exec", "push"} <= CLIENT


# --- changes that have to be found ---

RM = """self._shell(
                        quote_args("rm", "-f", path)
                        + "; "
                        + quote_args("rmdir", folder),
                        read_only=True,
                    )"""
BEFORE_RM = "\n" + " " * 20
MKDIR = 'quote_args("mkdir", "-m", "700", folder)'
QEMU = 'return self._shell("getprop ro.kernel.qemu", read_only=True).strip() == "1"'
CAT = 'self.serial, quote_args("cat", path), **pin'
IMPORT = "from adbwire.packagename import check_package\n"
CHANGES = {
    "an unmarked request through a bound method": (
        QEMU,
        'send = self._shell\n        send("reboot")\n        ' + QEMU,
    ),
    "the clean-up takes other dumps too": (
        RM,
        'self._shell(f"rm -f {DUMP_DIRECTORY}/uiprobe-*/screen.xml", read_only=True)',
    ),
    "the clean-up takes one more path": (RM, RM.replace("path)", 'path, "/sdcard/x")')),
    "the clean-up takes one more folder": (
        RM,
        RM.replace("folder)", 'folder, "/sdcard/x")'),
    ),
    "the clean-up takes everything in the folder": (
        RM,
        'self._shell(quote_args("rm", "-r", folder), read_only=True)',
    ),
    "the clean-up takes folders too": (RM, RM.replace('"-f"', '"-rf"')),
    "the clean-up takes the parent folder": (
        RM,
        RM.replace("folder)", "DUMP_DIRECTORY)"),
    ),
    "the clean-up takes the parent folders with it": (
        RM,
        RM.replace('"rmdir", ', '"rmdir", "-p", '),
    ),
    "the dump makes another folder": (
        'folder = path.rpartition("/")[0]',
        'folder = path.partition("/uiprobe")[0]',
    ),
    "the folder may be there already": (MKDIR, MKDIR.replace('"-m"', '"-p", "-m"')),
    "others may enter the folder": (MKDIR, MKDIR.replace("700", "755")),
    "the folder has the usual rights": (MKDIR, MKDIR.replace('"-m", "700", ', "")),
    "the dump runs also without its folder": ('+ " && "', '+ "; "'),
    "the name of the folder is the same each time": (
        "uiprobe-{secrets.token_hex(8)}",
        "uiprobe-dump",
    ),
    "a second clean-up after an error": (
        RM,
        RM + BEFORE_RM + 'self._shell("rm -f /sdcard/x", read_only=True)',
    ),
    "the path is another one by the time of the clean-up": (
        RM,
        'path = f"{DUMP_DIRECTORY}/uiprobe-*.xml"' + BEFORE_RM + RM,
    ),
    "the folder is another one by the time of the clean-up": (
        RM,
        "folder = DUMP_DIRECTORY" + BEFORE_RM + RM,
    ),
    "another operation of the client in a callback": (
        "lambda pin: self._client.exec_out(\n                    " + CAT + "\n",
        "lambda pin: self._client.push(self.serial, path, b'') or"
        " self._client.exec_out(\n                    " + CAT + "\n",
    ),
    "a callback that is given by its name": (
        QEMU,
        "def send(pin):\n            return self._client.shell(self.serial, 'reboot')\n"
        "        self._call(send, strict=False, changing=False)\n        " + QEMU,
    ),
    "the client in a variable": (QEMU, "client = self._client\n        " + QEMU),
    "getattr with a string": (
        QEMU,
        'getattr(self, "_shell")("reboot")\n        ' + QEMU,
    ),
    "getattr with a string that is put together": (
        QEMU,
        'getattr(self, "_sh" + "ell")("reboot")\n        ' + QEMU,
    ),
    "the names of the object": (
        QEMU,
        'vars(type(self))["x"](self)\n        ' + QEMU,
    ),
    "a method caller": (
        QEMU,
        'methodcaller("_shell", "reboot")(self)\n        ' + QEMU,
    ),
    "the client imported under another name": (
        IMPORT,
        IMPORT + "from adbwire.adb import AdbClient as Reader\n",
    ),
    "the module that lists devices under another name": (
        IMPORT,
        IMPORT + "from adbwire import select as other\n",
    ),
    "a whole module of adbwire": (IMPORT, IMPORT + "import adbwire.adb\n"),
    "a helper that puts the command together": (
        QEMU,
        "self._shell(_command(self), read_only=True)\n        " + QEMU,
    ),
    "another command in an old call": (QEMU, QEMU.replace("getprop ro", "setprop ro")),
    "a request that is not marked": (QEMU, QEMU.replace(", read_only=True", "")),
    "a mark that is worked out": (QEMU, QEMU.replace("=True", "=bool(1)")),
    "the same request once more": (
        QEMU,
        'self._shell("getprop ro.kernel.qemu", read_only=True)\n        ' + QEMU,
    ),
    "a request that is gone": (QEMU, "return False"),
    "a sender defined again": (
        "    def is_emulator(self)",
        "    def _shell(self, command, *, read_only=False):\n        return ''\n\n"
        "    def is_emulator(self)",
    ),
    "a pattern takes the name of the path": (
        'reason = ""\n',
        'reason = ""\n                match output.split(": ", 2):\n'
        '                    case ["ERROR", "Permission denied", path]:\n'
        '                        details["path"] = path\n',
    ),
    "a mapping pattern takes the name of the path": (
        'reason = ""\n',
        'reason = ""\n                match details:\n'
        '                    case {"output": _, **path}:\n'
        "                        pass\n",
    ),
    "a guard gives the path another value": (
        'reason = ""\n',
        'reason = ""\n                match output:\n'
        "                    case _ if (path := output):\n"
        "                        pass\n",
    ),
    "a request in a case": (
        QEMU,
        "match self.serial:\n            case _:\n"
        '                self._shell("reboot")\n        ' + QEMU,
    ),
    "a parameter in a private function": (
        "self._run_uiautomator(path)",
        'self._run_uiautomator(path + "; reboot")',
    ),
}


@pytest.mark.parametrize(("old", "new"), CHANGES.values(), ids=CHANGES)
def test_a_change_is_found(tmp_path: Path, old: str, new: str) -> None:
    file = "uiprobe/device/reads.py"
    source = (SRC / file).read_text(encoding="utf-8")
    assert source.count(old) == 1
    path = tmp_path / file
    path.parent.mkdir(parents=True)
    path.write_text(source, encoding="utf-8")
    assert failures([path], tmp_path, part=True) == []
    path.write_text(source.replace(old, new), encoding="utf-8")
    assert failures([path], tmp_path, part=True) != []


def test_a_changed_default_is_found(tmp_path: Path) -> None:
    file = "uiprobe/device/screen.py"
    source = (SRC / file).read_text(encoding="utf-8")
    old = "display: str | None = None"
    assert source.count(old) == 1
    path = tmp_path / file
    path.parent.mkdir(parents=True)
    path.write_text(source, encoding="utf-8")
    assert failures([path], tmp_path, part=True) == []
    path.write_text(source.replace(old, 'display: str | None = "1"'), encoding="utf-8")
    found = failures([path], tmp_path, part=True)
    assert any(
        "_screencap" in failure and "by default '1'" in failure for failure in found
    )
    # A name as the default gives a row that the list may not hold, also when it goes
    # into the command through a method.
    for more in ('command += ["-d", display]', 'command.extend(["-d", display])'):
        text = source.replace(old, "display: str | None = LAUNCHER_CATEGORY")
        text = text.replace('command += ["-d", display]', more)
        assert more in text
        path.write_text(text, encoding="utf-8")
        [row] = [r for r in scan([path], tmp_path)[0] if "exec_out" in r.call]
        assert not _is_written_out(row)


def test_each_kind_of_parameter_is_listed_with_its_default() -> None:
    source = (
        "def _f(a, /, b=1, *args, c, d=None, e=X, **kwargs): pass\n"
        "class C:\n    X = 1\n    def _g(self, x=(X, 2)): pass\n"
    )
    f, g = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)]
    assert _parameters(Function("f.py", "f", "_f", f)) == {
        "a": "a: parameter",
        "b": "b: parameter, by default 1",
        "args": "args: parameter",
        "c": "c: parameter",
        "d": "d: parameter, by default None",
        "e": f"e: parameter, by default X{NOT_WRITTEN_OUT}",
        "kwargs": "kwargs: parameter",
    }
    assert _parameters(Function("f.py", "f", "C._g", g)) == {
        "x": f"x: parameter, by default (X, 2){NOT_WRITTEN_OUT}"
    }


def test_a_source_file_that_is_not_read_is_found() -> None:
    files = [path for path in _source() if path.name != "listing.py"]
    assert any("select.devices(" in failure for failure in failures(files, SRC))


def test_a_changed_constant_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    # A command may be written in a constant of another module.
    for path in (
        "uiprobe.device.reads.DUMP_DIRECTORY",
        "uiprobe.device.screen.HOME_COMMAND",
        "uiprobe.device.foreground.IDENTITY_COMMAND",
        "uiprobe.device.reads.quote_args",
    ):
        with monkeypatch.context() as patch:
            patch.setattr(path, "reboot")
            assert failures(_source(), SRC) != [], path


# --- what arrives at a device ---

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
FOLDER = r"/data/local/tmp/uiprobe-[0-9a-f]{16}"
RESOLVE = r"cmd package resolve-activity --brief"
MARK = r"; echo uiprobe-exit:\$\?"
# Every command that arrives, as (service, pattern of the whole command).
ARRIVING = (
    ("shell", rf"mkdir -m 700 ({FOLDER}) && uiautomator dump \1/screen\.xml"),
    ("exec", rf"cat {FOLDER}/screen\.xml"),
    ("shell", rf"rm -f ({FOLDER})/screen\.xml; rmdir \1"),
    ("exec", r"screencap -p(?: -d [0-9]+)?"),
    ("shell", r"getprop ro\.(?:build\.version\.sdk|kernel\.qemu)"),
    ("shell", r"dumpsys (?:window(?: windows)?|activity activities)"),
    ("shell", r"dumpsys (?:input|input_method|display)"),
    ("shell", rf"dumpsys package {re.escape(SHOP)}"),
    ("shell", r"wm size"),
    (
        "shell",
        r"getprop ro\.kernel\.qemu; getprop ro\.serialno;"
        r" getprop ro\.build\.fingerprint;"
        r' echo "\$\(cat /proc/sys/kernel/random/boot_id 2>/dev/null\)"',
    ),
    (
        "shell",
        rf"{RESOLVE} -c android\.intent\.category\.LAUNCHER {re.escape(SHOP)}{MARK}",
    ),
    (
        "shell",
        rf"{RESOLVE} -a android\.intent\.action\.MAIN"
        rf" -c android\.intent\.category\.HOME{MARK}",
    ),
)
# What a public method of `Device` is called with; the others take nothing.
GIVEN: dict[str, Callable[[Device], object]] = {
    "check_pin": lambda d: d.check_pin(emulator=True),
    "display_for_image": lambda d: d.display_for_image(320, 640),
    "launcher_activity": lambda d: d.launcher_activity(SHOP),
    "package_uid": lambda d: d.package_uid(SHOP),
    "set_pin_watch": lambda d: d.set_pin_watch(None),
    "window_at": lambda d: d.window_at((10, 10)),
}


def test_only_known_commands_arrive(fake_adb, tmp_path: Path, capsys) -> None:
    screen = Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 640), text="Pay"),))
    android = FakeAndroid(fake_adb, SERIAL, (screen,), start="main", transport_id=7)
    device = Device(adb_server=fake_adb.address)
    device.pin_transport()
    for name in sorted(n for n in dir(Device) if not n.startswith("_")):
        if name in GIVEN:
            GIVEN[name](device)
        elif callable(value := getattr(device, name)):
            value()
    # A phone with two displays is asked which one is on.
    shots = [MULTIPLE_DISPLAYS_WARNING, PNG]
    android.override("screencap -p", lambda _command: shots.pop(0))
    android.override("dumpsys display", make(ID_ALL, ID_ALL).encode())
    android.override(f"screencap -p -d {ID_A}", PNG)
    assert device.screenshot() == PNG
    lines = (
        ["devices"],
        ["devices", "--json"],
        ["dump"],
        ["dump", "--json"],
        ["dump", "--brief"],
        ["find", "--text", "Pay"],
        ["screenshot", "-o", "PNG"],
        ["diagnose", "tap-window", "--package", SHOP],
    )
    assert {argv[0] for argv in lines} == set(uiprobe.cli._HANDLERS)
    for number, argv in enumerate(lines):
        words = [str(tmp_path / f"{number}.png") if w == "PNG" else w for w in argv]
        code = uiprobe.cli.run(["--adb-server", fake_adb.address, *words])
        assert code == 0, (argv, capsys.readouterr())
    used = Counter()
    for _, service, command in fake_adb.commands:
        fitting = [row for row in ARRIVING if row[0] == service]
        [row] = [row for row in fitting if re.fullmatch(row[1], command)]
        used[row] += 1
    assert set(used) == set(ARRIVING)  # none is spare
    # No other service was asked for: no file was sent, no port forwarded.
    services = {r.partition(":")[0] for r in fake_adb.requests}
    assert services == {"host", "shell", "exec"}
    assert android.pushed == []
    # Each dump's folder is removed once with its file, by their names, and nothing
    # else is.
    sent = [command for _, _, command in fake_adb.commands]
    made = [command.split()[3] for command in sent if command.startswith("mkdir ")]
    assert len(set(made)) == len(made) > 4
    assert [command for command in sent if re.search(r"\brm", command)] == [
        f"rm -f {folder}/screen.xml; rmdir {folder}" for folder in made
    ]
    assert android.folders == {}
