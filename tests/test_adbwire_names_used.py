"""Every adbwire name the other packages use is on adbwire's promised list.

adbwire keeps the list of the names that the tools built on it use
(`PROMISED` in tests/adbwire/test_promised_names.py) and checks that each one
exists. This test reads the source of the other five packages and every test
outside tests/adbwire with ast, and checks that each adbwire name they use is
on that list, and each one their source uses is on its list of the source's
names (`SOURCE`).

The reader works out which expressions may evaluate to an adbwire module: a
name bound to one (by an import, an assignment of a module, a walrus, a
``global`` or ``nonlocal``), an attribute of one that is a module,
``getattr(module, "literal")``, and a name another scanned module binds to one
and that is imported from it or read as its attribute. Names are bound per
lexical scope as Python binds them; a name bound more than once stands for
every module it is bound to.

It fails closed. Every such expression must be one of:

* the object of a literal attribute read, write or delete (``module.NAME``),
  which uses ``adbwire.M.NAME``;
* the first argument (or ``target=``) of ``getattr``, ``setattr``,
  ``delattr``, ``hasattr``, or of a ``setattr`` or ``delattr`` method
  (monkeypatch's), with a literal name, which uses that name; a ``hasattr``
  directly under ``assert not`` checks an absence and uses nothing;
* the value of a plain assignment to a name in a function or at module level
  (the uses of that name are read in turn).

Anything else (a module passed to a call, put in a tuple, bound in a class
body, a name that is not a literal, ...) is an escape. Each escape is counted
by its place (file, scope, line), and the escapes must be exactly those in
`ESCAPES`, which also names what each one reaches. ``from adbwire.M import N``
uses ``adbwire.M.N`` and ``import adbwire.M`` the module; a literal dotted path
given to monkeypatch uses that path. The paths that tests/test_old_names.py
looks up from its tables are checked against the list too.

Not seen: a module reached through a string other than monkeypatch's dotted
path (``importlib``, code run in a subprocess), and the members of a class
(``_PinMixin._shell_text``).
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from tests.adbwire.test_promised_names import PROMISED, SOURCE
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, is_gone

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
# The packages built on adbwire.
USERS = ("adbguest", "stateset", "uicrawl", "uidrive", "uiprobe")

# Each place where an adbwire module escapes the reader: (file, scope, line),
# with how many escapes it holds and the adbwire names reached there.
ESCAPES: dict[tuple[str, str, int], tuple[int, tuple[str, ...]]] = {
    # PACKAGES holds every package; a test reads __version__ of each, and the
    # ids of its parameters read __name__.
    ("tests/test_version.py", "<module>", 42): (
        1,
        ("adbwire.__name__", "adbwire.__version__"),
    ),
    # Both modules are unpacked from one tuple; three names are compared.
    (
        "tests/test_layer_moves.py",
        "test_package_rule_is_one_object_under_both_names",
        112,
    ): (
        1,
        (
            "adbwire.packagename.MAX_PACKAGE_LENGTH",
            "adbwire.packagename.PACKAGE_PATTERN",
            "adbwire.packagename.check_package",
        ),
    ),
    # The home of an error class is uiprobe.errors, else adbwire.errors; the
    # only one found in adbwire.errors alone is InputFailedError.
    (
        "tests/test_packages.py",
        "test_each_package_offers_the_errors_of_its_api",
        64,
    ): (1, ("adbwire.errors.InputFailedError",)),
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


# What a name may be bound to: an adbwire module ("adbwire", name), a scanned
# module of the project ("project", name), a name imported from a scanned
# module ("from", module, name), an expression to evaluate in a scope
# ("expr", node, scope), or None (anything else).
type _Value = (
    tuple[str, str] | tuple[str, str, str] | tuple[str, ast.expr, _Scope] | None
)
# What an expression may evaluate to: an adbwire module or a project module.
type _Token = tuple[str, str]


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


def _resolve_relative(package: str, level: int, module: str | None) -> str:
    """The absolute module of ``from <dots><module> import``."""
    parts = package.split(".") if package else []
    base = parts[: len(parts) - (level - 1)] if level > 1 else parts
    return ".".join([*base, *([module] if module else [])])


class _Binder(ast.NodeVisitor):
    """First pass over one file: scopes, where each node is evaluated, bindings."""

    def __init__(
        self,
        tree: ast.Module,
        modules: frozenset[str],
        project: frozenset[str],
        package: str,
    ) -> None:
        self.modules = modules
        self.project = project
        self.package = package
        self.module_scope = _Scope(tree, None, "<module>")
        self.scope = self.module_scope
        self.scope_of: dict[ast.AST, _Scope] = {}
        self.parent_of: dict[ast.AST, ast.AST] = {}
        self._nonlocal: list[tuple[_Scope, str, _Value]] = []
        self.imported: set[str] = set()  # the adbwire names imported
        # Imports in a class body that bind an adbwire module (escapes).
        self.class_imports: list[tuple[_Scope, ast.AST, str]] = []
        # Star imports from a scanned module: (scope, node, module).
        self.star_imports: list[tuple[_Scope, ast.AST, str]] = []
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

    def bind(self, name: str, value: _Value, *, walrus: bool = False) -> None:
        scope = self.scope
        if walrus:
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
            outer += node.type_params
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
        outer: list[ast.AST] = [
            *node.decorator_list,
            *node.type_params,
            *node.bases,
            *node.keywords,
        ]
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

    def _module_value(self, name: str) -> _Value:
        if name in self.modules:
            return ("adbwire", name)
        if name in self.project:
            return ("project", name)
        return None

    def _bind_import(self, node: ast.AST, name: str, value: _Value) -> None:
        if self.scope.is_class and value is not None and value[0] == "adbwire":
            self.class_imports.append((self.scope, node, str(value[1])))
        self.bind(name, value)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".")[0]
            if top == "adbwire":
                self.imported.add(alias.name)
            if alias.asname:
                self._bind_import(node, alias.asname, self._module_value(alias.name))
            else:
                self._bind_import(node, top, self._module_value(top))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level:
            source = _resolve_relative(self.package, node.level, node.module)
        else:
            source = node.module or ""
        from_adbwire = source.split(".")[0] == "adbwire"
        for alias in node.names:
            name = f"{source}.{alias.name}"
            if alias.name == "*":
                if source in self.project:
                    self.star_imports.append((self.scope, node, source))
                continue
            if from_adbwire:
                self.imported.add(name)
            value = self._module_value(name)
            if value is None and source in self.project:
                value = ("from", source, alias.name)
            self._bind_import(node, alias.asname or alias.name, value)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        target = node.targets[0]
        if len(node.targets) == 1 and isinstance(target, ast.Name):
            self.scope_of[node] = self.scope_of[target] = self.scope
            self.parent_of[target] = self.parent_of[node.value] = node
            self.bind(target.id, ("expr", node.value, self.scope))
            self.visit(node.value)
            return
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        target = node.target
        if isinstance(target, ast.Name) and node.value is not None:
            self.scope_of[node] = self.scope_of[target] = self.scope
            for child in (target, node.annotation, node.value):
                self.parent_of[child] = node
            self.bind(target.id, ("expr", node.value, self.scope))
            self.visit(node.annotation)
            self.visit(node.value)
            return
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.scope_of[node] = self.scope_of[node.target] = self.scope
        self.parent_of[node.target] = self.parent_of[node.value] = node
        self.bind(node.target.id, ("expr", node.value, self.scope), walrus=True)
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


def _literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_getattr(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
    )


@dataclass(eq=False)
class _File:
    """One file to read: its name in reports, its module and its tree."""

    name: str
    module: str
    package: str
    tree: ast.Module
    binder: _Binder | None = None


@dataclass
class Uses:
    """What the files use of adbwire."""

    names: dict[str, set[str]] = field(default_factory=dict)  # name: the files
    escapes: Counter[tuple[str, str, int]] = field(default_factory=Counter)


class _Reader:
    """Reads every file; resolves names across them; finds the escapes."""

    def __init__(self, files: list[_File], modules: frozenset[str]) -> None:
        self.modules = modules
        self.files = {file.module: file for file in files}
        project = frozenset(self.files)
        for file in files:
            file.binder = _Binder(file.tree, modules, project, file.package)
        self.uses = Uses()
        self._busy: set[object] = set()
        for file in files:
            self._read(file)

    # --- evaluation ---

    @staticmethod
    def _lookup(binder: _Binder, scope: _Scope, name: str) -> list[_Value]:
        """What `name` may be bound to where `scope` reads it. A class body
        sees its own names and those of the scopes around it; a function sees
        a name of its own only, else the nearest one outside it (class bodies
        left out)."""
        if name in scope.global_names:
            return binder.module_scope.bindings.get(name, [None])
        if name in scope.nonlocal_names:
            return binder.enclosing(scope, name).bindings.get(name, [None])
        found: list[_Value] = []
        if name in scope.bindings:
            found += scope.bindings[name]
            if not scope.is_class:
                return found
        parent = scope.parent
        while parent is not None:
            if not parent.is_class and name in parent.bindings:
                return found + parent.bindings[name]
            parent = parent.parent
        return found or [None]

    def _tokens_of(self, file: _File, value: _Value) -> set[_Token]:
        if value is None:
            return set()
        if len(value) == 2:
            kind, module = value
            return {(kind, module)}
        kind, first, second = value
        if kind == "from":
            return self._export(str(first), str(second))
        assert isinstance(first, ast.expr)
        assert isinstance(second, _Scope)
        return self.evaluate(file, first, second)

    def _export(self, module: str, name: str) -> set[_Token]:
        """What the module-level name `name` of a scanned module may be."""
        if f"{module}.{name}" in self.files:
            return {("project", f"{module}.{name}")}
        file = self.files.get(module)
        key = ("export", module, name)
        if file is None or file.binder is None or key in self._busy:
            return set()
        self._busy.add(key)
        try:
            values = file.binder.module_scope.bindings.get(name, [])
            return {t for value in values for t in self._tokens_of(file, value)}
        finally:
            self._busy.discard(key)

    def _attribute(self, tokens: set[_Token], attribute: str) -> set[_Token]:
        """What an attribute of what `tokens` stand for may be."""
        found: set[_Token] = set()
        for kind, module in tokens:
            if kind == "adbwire":
                if f"{module}.{attribute}" in self.modules:
                    found.add(("adbwire", f"{module}.{attribute}"))
            else:
                found |= self._export(module, attribute)
        return found

    def evaluate(self, file: _File, node: ast.AST, scope: _Scope) -> set[_Token]:
        """The modules (adbwire's or the project's) `node` may evaluate to."""
        key = ("node", id(node))
        if key in self._busy:
            return set()
        self._busy.add(key)
        try:
            return self._evaluate(file, node, scope)
        finally:
            self._busy.discard(key)

    def _evaluate(self, file: _File, node: ast.AST, scope: _Scope) -> set[_Token]:
        assert file.binder is not None
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            values = self._lookup(file.binder, scope, node.id)
            return {t for value in values for t in self._tokens_of(file, value)}
        if isinstance(node, ast.Attribute):
            return self._attribute(self.evaluate(file, node.value, scope), node.attr)
        if isinstance(node, ast.NamedExpr):
            return self.evaluate(file, node.value, scope)
        if _is_getattr(node):
            assert isinstance(node, ast.Call)
            attribute = _literal(node.args[1])
            if attribute is not None:
                return self._attribute(
                    self.evaluate(file, node.args[0], scope), attribute
                )
        return set()

    def _leaks(self, module: str) -> bool:
        """Whether a scanned module binds an adbwire module at module level."""
        file = self.files.get(module)
        if file is None or file.binder is None:
            return False
        return any(
            kind == "adbwire"
            for binding in file.binder.module_scope.bindings
            for kind, _ in self._export(module, binding)
        )

    def _live(self, tokens: set[_Token]) -> bool:
        return any(kind == "adbwire" or self._leaks(module) for kind, module in tokens)

    # --- uses ---

    def _use(self, file: _File, name: str) -> None:
        self.uses.names.setdefault(name, set()).add(file.name)

    def _escape(self, file: _File, scope: _Scope, node: ast.AST) -> None:
        line = getattr(node, "lineno", 0)
        self.uses.escapes[file.name, scope.qualname, line] += 1

    def normalize(self, path: str) -> str:
        """The adbwire name a dotted path stands for: the longest module it
        starts with, plus the next part when there is one."""
        parts = path.split(".")
        for end in range(len(parts), 0, -1):
            if ".".join(parts[:end]) in self.modules:
                return ".".join(parts[: end + 1])
        return path

    def _read(self, file: _File) -> None:
        binder = file.binder
        assert binder is not None
        for name in binder.imported:
            self._use(file, name)
        for scope, node, _module in binder.class_imports:
            self._escape(file, scope, node)
        for scope, node, module in binder.star_imports:
            if self._leaks(module):
                self._escape(file, scope, node)
        for node in ast.walk(file.tree):
            scope = binder.scope_of.get(node)
            if scope is None:
                continue
            if isinstance(node, ast.Attribute):
                for kind, module in self.evaluate(file, node.value, scope):
                    if kind == "adbwire":
                        self._use(file, f"{module}.{node.attr}")
            elif _attribute_call(node):
                assert isinstance(node, ast.Call)
                self._read_call(file, node, scope)
            if isinstance(
                node, ast.Name | ast.Attribute | ast.NamedExpr
            ) or _is_getattr(node):
                tokens = self.evaluate(file, node, scope)
                if self._live(tokens) and not self._followed(file, node, scope):
                    self._escape(file, scope, node)

    def _followed(self, file: _File, node: ast.AST, scope: _Scope) -> bool:
        """Whether a module that `node` evaluates to is used in a way read here."""
        assert file.binder is not None
        parent = file.binder.parent_of.get(node)
        if isinstance(parent, ast.Attribute):
            return parent.value is node
        if isinstance(parent, ast.Call):
            return (
                _attribute_call(parent) and bool(parent.args) and parent.args[0] is node
            )
        if isinstance(parent, ast.keyword):
            call = file.binder.parent_of.get(parent)
            return parent.arg == "target" and _attribute_call(call)
        if isinstance(parent, ast.Assign | ast.AnnAssign | ast.NamedExpr):
            return parent.value is node and _plain_binding(parent, scope)
        return False

    def _read_call(self, file: _File, call: ast.Call, scope: _Scope) -> None:
        keywords = {k.arg: k.value for k in call.keywords if k.arg is not None}
        target = call.args[0] if call.args else keywords.get("target")
        if target is None:
            return
        dotted = _literal(target)
        if dotted is not None:
            # monkeypatch's dotted form: "package.module.name".
            if isinstance(call.func, ast.Attribute) and (
                dotted.split(".")[0] == "adbwire"
            ):
                self._use(file, self.normalize(dotted))
            return
        tokens = self.evaluate(file, target, scope)
        if not self._live(tokens):
            return
        attribute = _literal(
            call.args[1] if len(call.args) > 1 else keywords.get("name")
        )
        if attribute is None:
            self._escape(file, scope, call)
            return
        if _is_absence_check(file, call):
            return
        for kind, module in tokens:
            if kind == "adbwire":
                self._use(file, f"{module}.{attribute}")


def _plain_binding(
    statement: ast.Assign | ast.AnnAssign | ast.NamedExpr, scope: _Scope
) -> bool:
    """Whether `statement` binds one name, outside a class body."""
    if isinstance(statement, ast.Assign):
        targets = statement.targets
        simple = len(targets) == 1 and isinstance(targets[0], ast.Name)
    else:
        simple = isinstance(statement.target, ast.Name)
    owner = scope
    if isinstance(statement, ast.NamedExpr):
        while owner.is_comprehension and owner.parent is not None:
            owner = owner.parent
    return simple and not owner.is_class


def _is_absence_check(file: _File, call: ast.Call) -> bool:
    """``assert not hasattr(module, "name")``: the name is not used."""
    assert file.binder is not None
    if not (isinstance(call.func, ast.Name) and call.func.id == "hasattr"):
        return False
    parent = file.binder.parent_of.get(call)
    grandparent = file.binder.parent_of.get(parent) if parent is not None else None
    return (
        isinstance(parent, ast.UnaryOp)
        and isinstance(parent.op, ast.Not)
        and isinstance(grandparent, ast.Assert)
        and grandparent.test is parent
    )


def _module_of(path: Path) -> tuple[str, str]:
    """The dotted module of a file under src/ or tests/, and its package."""
    relative = path.relative_to(SRC if path.is_relative_to(SRC) else ROOT)
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
        return ".".join(parts), ".".join(parts)
    return ".".join(parts), ".".join(parts[:-1])


def read_files(files: list[_File]) -> Uses:
    """Read the adbwire uses of `files` together."""
    return _Reader(files, adbwire_modules()).uses


def read(source: str, **others: str) -> Uses:
    """Read the adbwire uses of one piece of source (file ``<test>``, module
    ``probe``), with other modules given by name."""
    files = [_File("<test>", "probe", "", ast.parse(source))]
    files += [
        _File(module, module, module.rpartition(".")[0], ast.parse(text))
        for module, text in others.items()
    ]
    return read_files(files)


def names_used(paths: list[Path]) -> Uses:
    """Each adbwire name the files use, with the files, and the escapes."""
    files = []
    for path in sorted(paths):
        module, package = _module_of(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        files.append(_File(path.relative_to(ROOT).as_posix(), module, package, tree))
    return read_files(files)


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


def test_the_escapes_are_exactly_the_listed_ones() -> None:
    escapes = names_used(users_files()).escapes
    assert dict(escapes) == {place: count for place, (count, _) in ESCAPES.items()}
    for _, reached in ESCAPES.values():
        assert set(reached) <= PROMISED


def test_the_paths_of_the_old_names_table_are_promised() -> None:
    paths = old_names_paths()
    assert len(paths) > 80
    assert sorted(paths - PROMISED) == []


def names(uses: Uses) -> set[str]:
    return set(uses.names)


def escapes(uses: Uses) -> dict[tuple[str, int], int]:
    """The escapes of the probe source: (scope, line): how many."""
    return {
        (scope, line): count
        for (file, scope, line), count in uses.escapes.items()
        if file == "<test>"
    }


def test_the_reader_sees_each_form() -> None:
    uses = read("""\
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
assert not hasattr(adbwire.errors, "NOT_A_PROMISE")
adbwire.__version__
monkeypatch.setattr("adbwire.failure.EXIT_MARKER", "x")
""")
    assert names(uses) == {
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
    assert escapes(uses) == {}


def test_each_function_has_its_own_bindings() -> None:
    uses = read("""\
def one():
    from adbwire import pin as m
    m.AdbError

def two():
    from adbwire import errors as m
    m.AdbError
""")
    assert {"adbwire.pin.AdbError", "adbwire.errors.AdbError"} <= names(uses)
    assert escapes(uses) == {}


def test_a_name_bound_twice_stands_for_both_modules() -> None:
    uses = read("""\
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
    } <= names(uses)


def test_scopes_follow_python() -> None:
    uses = read("""\
from adbwire import pin

class Holder:
    pin = pin.DeviceInfo  # a class body sees the module's names
    def method(self):
        pin.FROM_THE_MODULE  # a method does not see the class's names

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
    assert {
        "adbwire.pin.DeviceInfo",
        "adbwire.pin.FROM_THE_MODULE",
        "adbwire.state.FROM_OUTER",
        "adbwire.pin.FROM_OUTER",
        "adbwire.select.FROM_GLOBAL",
    } <= names(uses)
    assert not {n for n in names(uses) if n.endswith("IN_COMPREHENSION")}
    assert escapes(uses) == {}


def test_keyword_forms_and_aliases_are_seen() -> None:
    uses = read("""\
from adbwire import pin

def test(monkeypatch):
    monkeypatch.setattr(pin, name="AdbError", value=None)
    monkeypatch.delattr(target=pin, name="REMOVED")
    subject = pin
    subject.THROUGH_ALIAS
    again = subject
    setattr(again, "SET", 1)
    (walrus := pin).IN_PLACE
    walrus.THROUGH_WALRUS
""")
    assert {
        "adbwire.pin.AdbError",
        "adbwire.pin.REMOVED",
        "adbwire.pin.THROUGH_ALIAS",
        "adbwire.pin.SET",
        "adbwire.pin.IN_PLACE",
        "adbwire.pin.THROUGH_WALRUS",
    } <= names(uses)
    assert escapes(uses) == {}


def test_a_module_reached_by_getattr_or_a_walrus_is_followed() -> None:
    uses = read("""\
import adbwire.pin
from adbwire import pin
getattr(adbwire, "pin").DeviceInfo
(p := pin).OTHER
p.AFTER
""")
    assert {
        "adbwire.pin",
        "adbwire.pin.DeviceInfo",
        "adbwire.pin.OTHER",
        "adbwire.pin.AFTER",
    } <= names(uses)
    assert escapes(uses) == {}


def test_type_parameters_are_read() -> None:
    uses = read("""\
from adbwire import pin

def f[T: pin.DeviceInfo](x: T) -> None:
    pass

class C[U: (pin.SEND_STOPPED, int)]:
    pass
""")
    assert {"adbwire.pin.DeviceInfo", "adbwire.pin.SEND_STOPPED"} <= names(uses)


def test_hasattr_uses_the_name_unless_under_assert_not() -> None:
    uses = read("""\
from adbwire import pin
assert hasattr(pin, "DeviceInfo")
if hasattr(pin, "MAYBE"):
    pass
assert not hasattr(pin, "GONE")
""")
    assert {"adbwire.pin.DeviceInfo", "adbwire.pin.MAYBE"} <= names(uses)
    assert "adbwire.pin.GONE" not in names(uses)


def test_a_use_that_cannot_be_followed_is_counted_where_it_is() -> None:
    uses = read("""\
import adbwire
from adbwire import pin, errors

def test(monkeypatch, name):
    monkeypatch.setattr(pin, name, None)
    getattr(errors, name)
    check(adbwire.state)
    name = "re"
    assert getattr(adbwire.packagename, name) is not None

MODULES = (pin,)
first, second = pin, errors

class Holder:
    from adbwire import select
    alias = pin

def give():
    return pin
""")
    assert escapes(uses) == {
        ("test", 5): 1,
        ("test", 6): 1,
        ("test", 7): 1,
        ("test", 9): 1,
        ("<module>", 11): 1,
        ("<module>", 12): 2,
        ("Holder", 15): 1,
        ("Holder", 16): 1,
        ("give", 19): 1,
    }


def test_a_module_held_by_another_scanned_module_is_followed() -> None:
    uses = read(
        """\
from helpers import device_pin
import helpers
device_pin.FROM_THE_NAME
helpers.device_pin.THROUGH_THE_MODULE
""",
        helpers="from adbwire import pin as device_pin\n",
    )
    assert {
        "adbwire.pin.FROM_THE_NAME",
        "adbwire.pin.THROUGH_THE_MODULE",
    } <= names(uses)
    assert escapes(uses) == {}
    star = read("from helpers import *\n", helpers="from adbwire import pin\n")
    assert escapes(star) == {("<module>", 1): 1}
