"""Every adbwire name the other packages use is on adbwire's promised list.

adbwire keeps the list of the names that the tools built on it use
(`PROMISED` in tests/adbwire/test_promised_names.py) and checks that each one
exists. This test reads the source of the other five packages and every test
outside tests/adbwire with ast, and checks that each adbwire name they use is
on that list, and each one their source uses is on its list of the source's
names (`SOURCE`). A name counts when it is

* imported: ``from adbwire.M import N`` gives ``adbwire.M.N`` (the module
  itself when N is one), ``import adbwire.M`` (also with ``as``) and ``from
  adbwire import M`` give the module ``adbwire.M``;
* reached through a name bound to an adbwire module: ``M.N`` read, written or
  deleted, and ``setattr``, ``getattr``, ``delattr`` and
  ``monkeypatch.setattr`` or ``monkeypatch.delattr`` with the module and a
  literal name (positional or keyword), or with a literal dotted path.

Names are bound per lexical scope, as Python binds them (functions, lambdas,
comprehensions, class bodies, ``global`` and ``nonlocal``), from imports and
from simple assignments of a module (``subject = pin``). A name bound more
than once in a scope stands for every module it is bound to there.

The reader fails closed: a use of an adbwire module that it cannot follow (the
module passed to a call, put in a tuple, a ``setattr`` without a literal
name, ...) is reported, and the test fails unless the place is listed in
`ESCAPES` with the names it reaches. The paths that tests/test_old_names.py
looks up from its tables are checked against the list too.

Not seen: a module reached through a string other than the dotted path of a
``monkeypatch`` call (``importlib``, code run in a subprocess), and the
members of a class (``_PinMixin._shell_text``).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from tests.adbwire.test_promised_names import PROMISED, SOURCE
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, is_gone

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
# The packages built on adbwire.
USERS = ("adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")

# Places where an adbwire module is used in a way the reader cannot follow:
# (file, scope, module) and the adbwire names reached there.
ESCAPES: dict[tuple[str, str, str], tuple[str, ...]] = {
    # PACKAGES holds every package; a test reads the __version__ of each.
    ("tests/test_version.py", "<module>", "adbwire"): ("adbwire.__version__",),
    # Both modules are unpacked from one tuple; three names are compared.
    (
        "tests/test_layer_moves.py",
        "test_package_rule_is_one_object_under_both_names",
        "adbwire.packagename",
    ): (
        "adbwire.packagename.MAX_PACKAGE_LENGTH",
        "adbwire.packagename.PACKAGE_PATTERN",
        "adbwire.packagename.check_package",
    ),
    # The home of an error class is uiprobe.errors, else adbwire.errors; the
    # only one found in adbwire.errors alone is InputFailedError.
    (
        "tests/test_packages.py",
        "test_each_package_offers_the_errors_of_its_api",
        "adbwire.errors",
    ): ("adbwire.errors.InputFailedError",),
}

# Calls that name an attribute of their first argument.
_ATTRIBUTE_FUNCTIONS = frozenset({"setattr", "getattr", "delattr", "hasattr"})
# Methods (of monkeypatch) that do so.
_ATTRIBUTE_METHODS = frozenset({"setattr", "delattr"})
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def adbwire_modules() -> frozenset[str]:
    """The dotted names of adbwire and of each of its modules (the checkout's)."""
    modules = {"adbwire"}
    for path in (SRC / "adbwire").rglob("*.py"):
        parts = path.relative_to(SRC).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        modules.add(".".join(parts))
    return frozenset(modules)


def _dotted(node: ast.AST) -> list[str] | None:
    """``a.b.c`` as ``["a", "b", "c"]``; None when it does not start at a name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


# A binding: an adbwire module, an expression to resolve in the scope it is
# evaluated in, or None (anything else).
type _Value = str | tuple[ast.expr, _Scope] | None


@dataclass(eq=False)
class _Scope:
    """One lexical scope and the bindings made in it."""

    node: ast.AST
    parent: _Scope | None
    qualname: str
    bindings: dict[str, list[_Value]] = field(default_factory=dict)
    global_names: set[str] = field(default_factory=set)
    nonlocal_names: set[str] = field(default_factory=set)

    @property
    def is_class(self) -> bool:
        return isinstance(self.node, ast.ClassDef)

    @property
    def is_comprehension(self) -> bool:
        return isinstance(self.node, _COMPREHENSIONS)


def _scope_name(node: ast.AST) -> str:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name
    return f"<{type(node).__name__.lower()}>"


def _all_arguments(arguments: ast.arguments) -> list[ast.arg]:
    found = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    found += [a for a in (arguments.vararg, arguments.kwarg) if a is not None]
    return found


class _Binder(ast.NodeVisitor):
    """First pass: the scopes, where each node is evaluated, and the bindings."""

    def __init__(self, tree: ast.Module, modules: frozenset[str]) -> None:
        self.modules = modules
        self.module_scope = _Scope(tree, None, "<module>")
        self.scope = self.module_scope
        self.scope_of: dict[ast.AST, _Scope] = {}
        self.parent_of: dict[ast.AST, ast.AST] = {}
        self._nonlocal: list[tuple[_Scope, str, _Value]] = []
        self.imported: set[str] = set()  # the adbwire names imported
        self.visit(tree)
        for scope, name, value in self._nonlocal:
            owner = self.enclosing(scope, name)
            owner.bindings.setdefault(name, []).append(value)

    def enclosing(self, scope: _Scope, name: str) -> _Scope:
        """The function scope that a ``nonlocal`` name of `scope` lives in."""
        parent = scope.parent
        while parent is not None and parent is not self.module_scope:
            if not parent.is_class:
                if name in parent.nonlocal_names:
                    return self.enclosing(parent, name)
                if name in parent.bindings:
                    return parent
            parent = parent.parent
        return self.module_scope

    def bind(self, name: str, value: _Value) -> None:
        scope = self.scope
        if isinstance(value, tuple):
            # A walrus binds outside the comprehensions it is in.
            while scope.is_comprehension and scope.parent is not None:
                scope = scope.parent
        if name in scope.global_names:
            self.module_scope.bindings.setdefault(name, []).append(value)
        elif name in scope.nonlocal_names:
            self._nonlocal.append((scope, name, value))
        else:
            scope.bindings.setdefault(name, []).append(value)

    def generic_visit(self, node: ast.AST) -> None:
        self.scope_of[node] = self.scope
        for child in ast.iter_child_nodes(node):
            self.parent_of[child] = node
        super().generic_visit(node)

    def _visit_in(
        self, scope: _Scope, nodes: list[ast.AST], parent: ast.AST | None = None
    ) -> None:
        outer, self.scope = self.scope, scope
        for node in nodes:
            if parent is not None:
                self.parent_of[node] = parent
            self.visit(node)
        self.scope = outer

    def _enter(self, node: ast.AST) -> _Scope:
        qualname = _scope_name(node)
        if self.scope is not self.module_scope:
            qualname = f"{self.scope.qualname}.{qualname}"
        return _Scope(node, self.scope, qualname)

    # --- scopes ---

    def _visit_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
    ) -> None:
        self.scope_of[node] = self.scope
        arguments = node.args
        outer: list[ast.AST] = [*arguments.defaults]
        outer += [d for d in arguments.kw_defaults if d is not None]
        if not isinstance(node, ast.Lambda):
            outer += node.decorator_list
            outer += [a.annotation for a in _all_arguments(arguments) if a.annotation]
            if node.returns is not None:
                outer.append(node.returns)
            self.bind(node.name, None)
        self._visit_in(self.scope, outer, node)
        inner = self._enter(node)
        for argument in _all_arguments(arguments):
            inner.bindings.setdefault(argument.arg, []).append(None)
        body: list[ast.AST] = (
            [node.body] if isinstance(node, ast.Lambda) else list(node.body)
        )
        self._visit_in(inner, body, node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._visit_function(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope_of[node] = self.scope
        outer: list[ast.AST] = [*node.decorator_list, *node.bases, *node.keywords]
        self._visit_in(self.scope, outer, node)
        self.bind(node.name, None)
        self._visit_in(self._enter(node), list(node.body), node)

    def _visit_comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
    ) -> None:
        self.scope_of[node] = self.scope
        first = node.generators[0]
        self.parent_of[first] = node
        self._visit_in(self.scope, [first.iter], first)
        inner = self._enter(node)
        parts: list[ast.AST] = []
        for index, generator in enumerate(node.generators):
            self.parent_of[generator] = node
            self.scope_of[generator] = inner
            own = [generator.target, *generator.ifs]
            if index:
                own.append(generator.iter)
            for part in own:
                self.parent_of[part] = generator
            parts += own
        tail = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        for part in tail:
            self.parent_of[part] = node
        self._visit_in(inner, parts + tail)

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node)

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node)

    # --- bindings ---

    def visit_Global(self, node: ast.Global) -> None:
        self.scope.global_names.update(node.names)
        self.generic_visit(node)

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.scope.nonlocal_names.update(node.names)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".")[0]
            if top == "adbwire":
                self.imported.add(alias.name)
            if alias.asname:
                self.bind(alias.asname, alias.name if top == "adbwire" else None)
            else:
                self.bind(top, "adbwire" if top == "adbwire" else None)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        from_adbwire = (
            not node.level
            and node.module is not None
            and node.module.split(".")[0] == "adbwire"
        )
        for alias in node.names:
            name = f"{node.module}.{alias.name}"
            if from_adbwire:
                self.imported.add(name)
            module = name if from_adbwire and name in self.modules else None
            self.bind(alias.asname or alias.name, module)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        target = node.targets[0]
        if len(node.targets) == 1 and isinstance(target, ast.Name):
            self.scope_of[node] = self.scope_of[target] = self.scope
            self.parent_of[target] = self.parent_of[node.value] = node
            self.bind(target.id, (node.value, self.scope))
            self.visit(node.value)
            return
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        target = node.target
        if isinstance(target, ast.Name) and node.value is not None:
            self.scope_of[node] = self.scope_of[target] = self.scope
            for child in (target, node.annotation, node.value):
                self.parent_of[child] = node
            self.bind(target.id, (node.value, self.scope))
            self.visit(node.annotation)
            self.visit(node.value)
            return
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.scope_of[node] = self.scope_of[node.target] = self.scope
        self.parent_of[node.target] = self.parent_of[node.value] = node
        self.bind(node.target.id, (node.value, self.scope))
        self.visit(node.value)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store | ast.Del):
            self.bind(node.id, None)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.bind(node.name, None)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        if node.name:
            self.bind(node.name, None)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        if node.name:
            self.bind(node.name, None)
        self.generic_visit(node)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest:
            self.bind(node.rest, None)
        self.generic_visit(node)


def _attribute_call(node: ast.AST | None) -> bool:
    """A call of setattr, getattr, delattr or hasattr, or of a method
    ``setattr`` or ``delattr`` (monkeypatch's)."""
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in _ATTRIBUTE_FUNCTIONS
    return isinstance(function, ast.Attribute) and function.attr in _ATTRIBUTE_METHODS


class _Reader:
    """The adbwire names one file uses, and the uses it cannot follow."""

    def __init__(self, tree: ast.Module, modules: frozenset[str]) -> None:
        self.modules = modules
        self.binder = _Binder(tree, modules)
        self.names: set[str] = set(self.binder.imported)
        # (scope, module) of each use that cannot be followed: its code.
        self.escapes: dict[tuple[str, str], str] = {}
        self._resolving: set[int] = set()
        self._read(tree)

    # --- resolution ---

    def _lookup(self, scope: _Scope, name: str) -> list[_Value]:
        """What `name` may be bound to where `scope` reads it."""
        module_scope = self.binder.module_scope
        if name in scope.global_names:
            return module_scope.bindings.get(name, [None])
        if name in scope.nonlocal_names:
            return self.binder.enclosing(scope, name).bindings.get(name, [None])
        if name in scope.bindings:
            return scope.bindings[name]
        parent = scope.parent
        while parent is not None:
            if not parent.is_class and name in parent.bindings:
                return parent.bindings[name]
            parent = parent.parent
        return [None]

    def _modules_of_name(self, scope: _Scope, name: str) -> set[str]:
        """The adbwire modules `name` may stand for in `scope`."""
        found: set[str] = set()
        for value in self._lookup(scope, name):
            if isinstance(value, str):
                found.add(value)
            elif value is not None:
                expression, where = value
                if id(expression) in self._resolving:
                    continue
                self._resolving.add(id(expression))
                try:
                    found |= self.modules_of(expression, where)
                finally:
                    self._resolving.discard(id(expression))
        return found

    def normalize(self, full: list[str]) -> str | None:
        """The adbwire name a dotted path stands for: the longest module it
        starts with, plus the next part when there is one."""
        for end in range(len(full), 0, -1):
            if ".".join(full[:end]) in self.modules:
                return ".".join(full[: end + 1])
        return None

    def names_of(self, node: ast.AST, scope: _Scope) -> set[str]:
        """The adbwire names a dotted expression may stand for."""
        parts = _dotted(node)
        if parts is None:
            return set()
        found = set()
        for module in self._modules_of_name(scope, parts[0]):
            name = self.normalize([*module.split("."), *parts[1:]])
            if name is not None:
                found.add(name)
        return found

    def modules_of(self, node: ast.AST, scope: _Scope) -> set[str]:
        """The adbwire modules an expression may stand for."""
        return {name for name in self.names_of(node, scope) if name in self.modules}

    # --- uses ---

    def _escape(self, scope: _Scope, modules: set[str], code: str) -> None:
        for module in modules:
            self.escapes.setdefault((scope.qualname, module), code)

    def _read(self, tree: ast.Module) -> None:
        scope_of, parent_of = self.binder.scope_of, self.binder.parent_of
        for node in ast.walk(tree):
            scope = scope_of.get(node)
            if scope is None:
                continue
            if isinstance(node, ast.Attribute):
                self.names |= self.names_of(node, scope)
            elif isinstance(node, ast.Call):
                self._read_call(node, scope)
            if isinstance(node, ast.Attribute) or (
                isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
            ):
                modules = self.modules_of(node, scope)
                parent = parent_of.get(node)
                if modules and not self._followed(node, parent):
                    code = ast.unparse(parent if parent is not None else node)
                    self._escape(scope, modules, code)

    def _followed(self, node: ast.AST, parent: ast.AST | None) -> bool:
        """Whether the reader follows a module used as `node` in `parent`."""
        if isinstance(parent, ast.Attribute):
            return parent.value is node
        if isinstance(parent, ast.Assign):
            target = parent.targets[0]
            return len(parent.targets) == 1 and isinstance(target, ast.Name)
        if isinstance(parent, ast.AnnAssign | ast.NamedExpr):
            return parent.value is node and isinstance(parent.target, ast.Name)
        if isinstance(parent, ast.keyword):
            call = self.binder.parent_of.get(parent)
            return parent.arg == "target" and _attribute_call(call)
        if isinstance(parent, ast.Call):
            return (
                _attribute_call(parent) and bool(parent.args) and parent.args[0] is node
            )
        return False

    def _read_call(self, call: ast.Call, scope: _Scope) -> None:
        if not _attribute_call(call):
            return
        keywords = {k.arg: k.value for k in call.keywords if k.arg is not None}
        target = call.args[0] if call.args else keywords.get("target")
        if target is None:
            return
        if isinstance(target, ast.Constant) and isinstance(target.value, str):
            # monkeypatch's dotted form: "package.module.name".
            if isinstance(call.func, ast.Attribute) and (
                target.value.split(".")[0] == "adbwire"
            ):
                self.names.add(self.normalize(target.value.split(".")) or target.value)
            return
        modules = self.modules_of(target, scope)
        if not modules:
            return
        attribute = call.args[1] if len(call.args) > 1 else keywords.get("name")
        if not (
            isinstance(attribute, ast.Constant) and isinstance(attribute.value, str)
        ):
            self._escape(scope, modules, ast.unparse(call))
            return
        if isinstance(call.func, ast.Name) and call.func.id == "hasattr":
            return  # a check that a name is absent uses nothing
        self.names |= {f"{module}.{attribute.value}" for module in modules}


def read(source: str) -> _Reader:
    """Read the adbwire uses of one file's source."""
    return _Reader(ast.parse(source), adbwire_modules())


@dataclass
class Uses:
    """What the users' files use of adbwire."""

    names: dict[str, set[str]]  # name: the files
    escapes: dict[tuple[str, str, str], str]  # (file, scope, module): the code


def names_used(files: list[Path]) -> Uses:
    """Each adbwire name the files use, with the files, and the escapes."""
    modules = adbwire_modules()
    uses = Uses({}, {})
    for path in sorted(files):
        file = path.relative_to(ROOT).as_posix()
        reader = _Reader(ast.parse(path.read_text(encoding="utf-8")), modules)
        for name in reader.names:
            uses.names.setdefault(name, set()).add(file)
        for (scope, module), code in reader.escapes.items():
            uses.escapes[file, scope, module] = code
    return uses


def users_files() -> list[Path]:
    """The source of the packages on adbwire and every test outside tests/adbwire."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    tests = ROOT / "tests"
    files += [
        path
        for path in tests.rglob("*.py")
        if not path.is_relative_to(tests / "adbwire")
    ]
    return files


def old_names_paths() -> set[str]:
    """The adbwire paths that tests/test_old_names.py needs to resolve: the new
    names of its table, and the names of the tree before the split that it
    looks for at an adbwire module (in
    `test_every_public_name_of_the_base_still_has_a_place`)."""
    table = dict(OLD_NAMES)
    needed = {new for _, new in OLD_NAMES if new and new.split(".")[0] == "adbwire"}
    for module, names in BASE.items():
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        target = table.get(module) if is_gone(module) else module
        if target is None or target.split(".")[0] != "adbwire":
            continue
        needed |= {
            f"{target}.{name}" for name in names if f"{module}.{name}" not in table
        }
    return needed


def test_every_adbwire_name_used_is_promised() -> None:
    used = names_used(users_files()).names
    missing = {
        name: sorted(files) for name, files in used.items() if name not in PROMISED
    }
    assert missing == {}
    # A name the tools' source uses is on the list of the source's names.
    in_source = {
        name: sorted(files)
        for name, files in used.items()
        if name not in SOURCE and any(file.startswith("src/") for file in files)
    }
    assert in_source == {}


def test_every_use_the_reader_cannot_follow_is_listed() -> None:
    escapes = names_used(users_files()).escapes
    unlisted = {key: code for key, code in escapes.items() if key not in ESCAPES}
    assert unlisted == {}
    assert set(ESCAPES) == set(escapes)
    for reached in ESCAPES.values():
        assert set(reached) <= PROMISED


def test_the_paths_of_the_old_names_table_are_promised() -> None:
    paths = old_names_paths()
    assert len(paths) > 80
    assert sorted(paths - PROMISED) == []


def test_the_reader_sees_each_form() -> None:
    reader = read("""
import adbwire
import adbwire.pin
import adbwire.errors as errors
from adbwire import adb as adb_module, select
from adbwire.pin import _PinMixin, _SCRIPT_START
from adbwire._json import dumps

adbwire.pin._FIXED_FLOOR
errors.AdbError
adb_module.DEFAULT_SERVER = None
select.IDENTITY_COMMAND.split
monkeypatch.setattr(adb_module, "START_RETRY_SECONDS", 0.1)
getattr(adbwire.state, "_DeviceState")
hasattr(adbwire.errors, "NOT_A_PROMISE")
adbwire.__version__
monkeypatch.setattr("adbwire.failure.EXIT_MARKER", "x")
""")
    assert reader.names == {
        "adbwire",
        "adbwire.__version__",
        "adbwire._json.dumps",
        "adbwire.adb",
        "adbwire.adb.DEFAULT_SERVER",
        "adbwire.adb.START_RETRY_SECONDS",
        "adbwire.errors",
        "adbwire.errors.AdbError",
        "adbwire.failure.EXIT_MARKER",
        "adbwire.pin",
        "adbwire.pin._FIXED_FLOOR",
        "adbwire.pin._PinMixin",
        "adbwire.pin._SCRIPT_START",
        "adbwire.select",
        "adbwire.select.IDENTITY_COMMAND",
        "adbwire.state",
        "adbwire.state._DeviceState",
    }
    assert reader.escapes == {}


def test_each_function_has_its_own_bindings() -> None:
    reader = read("""
def one():
    from adbwire import pin as m
    m.AdbError

def two():
    from adbwire import errors as m
    m.AdbError
""")
    assert {"adbwire.pin.AdbError", "adbwire.errors.AdbError"} <= reader.names
    assert reader.escapes == {}


def test_a_name_bound_twice_stands_for_both_modules() -> None:
    reader = read("""
from adbwire import pin as m
m.SEND_STOPPED
from adbwire import errors as m
m.AdbError
""")
    assert {
        "adbwire.pin.SEND_STOPPED",
        "adbwire.pin.AdbError",
        "adbwire.errors.SEND_STOPPED",
        "adbwire.errors.AdbError",
    } <= reader.names


def test_scopes_follow_python() -> None:
    reader = read("""
from adbwire import pin

class Holder:
    from adbwire import errors as pin
    pin.IN_THE_CLASS
    def method(self):
        pin.FROM_THE_MODULE  # a class body does not enclose its methods

def outer():
    from adbwire import state as near
    def inner():
        near.FROM_OUTER
    def rebound():
        nonlocal near
        near = pin
    return inner

def set_global():
    global far
    from adbwire import select as far

def read_global():
    far.FROM_GLOBAL

[pin.IN_COMPREHENSION for pin in range(3)]
""")
    assert "adbwire.errors.IN_THE_CLASS" in reader.names
    assert "adbwire.pin.IN_THE_CLASS" not in reader.names
    assert "adbwire.pin.FROM_THE_MODULE" in reader.names
    assert "adbwire.errors.FROM_THE_MODULE" not in reader.names
    assert {"adbwire.state.FROM_OUTER", "adbwire.pin.FROM_OUTER"} <= reader.names
    assert "adbwire.select.FROM_GLOBAL" in reader.names
    assert not {n for n in reader.names if n.endswith("IN_COMPREHENSION")}


def test_keyword_forms_and_aliases_are_seen() -> None:
    reader = read("""
from adbwire import pin

def test(monkeypatch):
    monkeypatch.setattr(pin, name="AdbError", value=None)
    monkeypatch.delattr(target=pin, name="REMOVED")
    subject = pin
    subject.THROUGH_ALIAS
    again = subject
    setattr(again, "SET", 1)
    if (walrus := pin):
        walrus.THROUGH_WALRUS
""")
    assert {
        "adbwire.pin.AdbError",
        "adbwire.pin.REMOVED",
        "adbwire.pin.THROUGH_ALIAS",
        "adbwire.pin.SET",
        "adbwire.pin.THROUGH_WALRUS",
    } <= reader.names
    assert reader.escapes == {}


def test_a_use_that_cannot_be_followed_is_reported() -> None:
    reader = read("""
import adbwire
from adbwire import pin, errors

def test(monkeypatch, name):
    monkeypatch.setattr(pin, name, None)
    getattr(errors, name)
    check(adbwire.state)

MODULES = (pin,)
first, second = pin, errors
""")
    assert set(reader.escapes) == {
        ("test", "adbwire.pin"),
        ("test", "adbwire.errors"),
        ("test", "adbwire.state"),
        ("<module>", "adbwire.pin"),
        ("<module>", "adbwire.errors"),
    }
