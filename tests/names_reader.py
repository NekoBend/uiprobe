"""A reader of the names that the source and tests use from one target.

A target is a package (``adbwire``) or one module inside a package
(``uiprobe._clishared``), given by its dotted prefix. Each name that some
files use from it is checked against a promised list, by the tests that use
this reader (tests/test_adbwire_names_used.py,
tests/test_clishared_names_used.py). The modules of the target are worked
out from the checkout; the packages around it (``uiprobe`` for
``uiprobe._clishared``) are followed only to reach it: ``uiprobe.device``
is no use of ``uiprobe._clishared``.

The reader reads the files with ast and works out which expressions may
evaluate to a module of the target (or a package around it): a name bound
to one (by an import, an assignment of a module, a walrus, a ``global`` or
``nonlocal``), an attribute of one that is a module, ``getattr(module,
"literal")``, a name another scanned module binds to one and that is
imported from it or read as its attribute, and an element of a tuple, list
or set of modules (indexed, iterated by a loop or a comprehension, or given
to a ``parametrize`` of one name that decorates a function or a class, whose
parameter (in the function, or in the methods of the class) and ``ids``
lambda then get the elements; a parameter that a test it decorates does not
take is an escape, as a fixture may receive it). Names are bound per
lexical scope as Python binds them; a name bound more than once stands for
every module it is bound to.

It fails closed. Every such expression must be one of:

* the object of a literal attribute read, write or delete (``module.NAME``),
  which uses ``<module>.NAME``;
* the first argument (or ``target=``) of ``getattr``, ``setattr``,
  ``delattr``, ``hasattr``, or of a ``setattr`` or ``delattr`` method
  (monkeypatch's), with a literal name, which uses that name; a ``hasattr``
  directly under ``assert not`` checks an absence and uses nothing;
* the value of a plain assignment to a name in a function or at module level
  (the uses of that name are read in turn);
* an element of a tuple, list or set that is itself used as above.

Anything else (a module passed to a call, a container unpacked, a module bound
in a class body, a star import from the target or a package around it, a name
that is not a literal, a ``parametrize`` given as ``pytestmark`` or with
``indirect``, ...) is an escape. Each escape is counted by its place
(file, scope, line); each test that uses the reader keeps the exact list of
its escapes, which names what each one reaches and works those names out
again from the test's own data. ``from <target>.M import N`` uses
``<target>.M.N`` and ``import <target>.M`` the module.

A dotted path given to monkeypatch is walked for real, from the longest
module it starts with, and each part read from a module of the target on the
way is used (a path that is a module of the target uses that module); a
path that cannot be walked is an escape. The path may be a literal, or an
f-string, a ``+``, a conditional, or a name, whose strings are worked out
from literals (a name bound to a literal, or to the elements of a literal
tuple, list or set iterated by a loop, a comprehension or a parametrize);
each string is walked. A collection whose contents may have changed is not
worked out: a name that a method changes (``append``, ``update``, ...), an
augmented assignment, an item set or deleted, a call that is not known to
leave it as it is, or another name or container that keeps it makes the
elements of that name unknown (changes are not followed). A path whose
strings are not worked out is an escape
when it may lead into the target: when the text it surely starts with may
start a path into it, or names a module that leads to it through modules
held as attributes.

Not seen: a module reached through a string other than monkeypatch's dotted
path (``importlib``, code run in a subprocess), a path given to monkeypatch
unpacked from a container (``monkeypatch.setattr(*target, value)``), and the
members of a class (``_PinMixin._shell_text``). `imports_of` works out what
each file imports, by statement and by a string, for tests that pick their
files by what they import, and `string_imports` counts the calls that import
by a string, and `loaded_modules` those that take one out of the
interpreter's table by a literal key. The tables of modules in
tests/test_version.py are not followed: `mentioned_names` gives every name
that a source may read from them, and `takes_version_tables` which files
import them.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import re
import string
import types
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

# Each place where a module of the target escapes the reader: (file, scope,
# line), with how many escapes it holds, the names of the target reached
# there, and how to work those names out from the test's own data (compared
# with them).
type Escapes = dict[
    tuple[str, str, int], tuple[int, tuple[str, ...], Callable[[], tuple[str, ...]]]
]

# Calls that name an attribute of their first argument.
_ATTRIBUTE_FUNCTIONS = frozenset({"setattr", "getattr", "delattr", "hasattr"})
# Methods (of monkeypatch) that do so.
_ATTRIBUTE_METHODS = frozenset({"setattr", "delattr"})
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# The most strings a path is worked out to; more stand for "not known".
_MANY = 1000
# Methods that change the collection they are called on.
_CHANGING_METHODS = frozenset(
    {
        "add",
        "append",
        "clear",
        "difference_update",
        "discard",
        "extend",
        "insert",
        "intersection_update",
        "pop",
        "popitem",
        "remove",
        "reverse",
        "setdefault",
        "sort",
        "symmetric_difference_update",
        "update",
    }
)
# Calls that are handed a collection and leave it as it is.
_HARMLESS_FUNCTIONS = frozenset(
    {
        "all",
        "any",
        "enumerate",
        "frozenset",
        "iter",
        "len",
        "list",
        "max",
        "min",
        "reversed",
        "set",
        "sorted",
        "sum",
        "tuple",
        "zip",
    }
)
_HARMLESS_METHODS = frozenset({"join", "parametrize"})
# The expressions that may evaluate to a module or a container of modules.
_VALUES = (
    ast.Name,
    ast.Attribute,
    ast.NamedExpr,
    ast.Tuple,
    ast.List,
    ast.Set,
    ast.Subscript,
)
# What a module may be: one of the target ("target"), a package around the
# target ("outer") or a scanned module of the project ("project").
_TARGET = "target"
_OUTER = "outer"
_PROJECT = "project"


@dataclass(frozen=True)
class Target:
    """What the names are read from: `prefix` and its modules (`modules`),
    and the packages around it (`outer`), which lead to it."""

    prefix: str
    modules: frozenset[str]
    outer: frozenset[str]

    def covers(self, name: str) -> bool:
        """Whether `name` is the target or a name inside it."""
        return name == self.prefix or name.startswith(f"{self.prefix}.")


def source_root(package: str) -> Path:
    """The folder that holds the source of the top-level package `package`.

    It is src when src/<package>/__init__.py exists. A folder there without
    that file does not count: after a `git pull` a removed package can leave
    its __pycache__ behind. Otherwise it is the folder where the package is
    installed. Raises ModuleNotFoundError when neither has it.
    """
    if (SRC / package / "__init__.py").is_file():
        return SRC
    spec = importlib.util.find_spec(package)
    if spec is None or spec.origin is None or not spec.submodule_search_locations:
        msg = f"no package {package} in {SRC}, and none is installed"
        raise ModuleNotFoundError(msg)
    return Path(spec.origin).parents[1]


def target(prefix: str) -> Target:
    """The target `prefix` (a package or a module).

    Its modules are read from the source of its top-level package, in this
    checkout or where it is installed (`source_root`).
    """
    parts = prefix.split(".")
    root = source_root(parts[0])
    folder = root.joinpath(*parts)
    modules = {prefix}
    if folder.is_dir():
        for path in folder.rglob("*.py"):
            names = path.relative_to(root).with_suffix("").parts
            if names[-1] == "__init__":
                names = names[:-1]
            modules.add(".".join(names))
    elif not folder.with_suffix(".py").is_file():
        msg = f"no package or module {prefix} in {root}"
        raise ModuleNotFoundError(msg)
    outer = {".".join(parts[:end]) for end in range(1, len(parts))}
    return Target(prefix, frozenset(modules), frozenset(outer))


# What a name may be bound to: a module ((kind, name), a kind above), a name
# imported from a scanned module ("from", module, name), an expression to
# evaluate in a scope ("expr", node, scope), or None (anything else).
type _Value = (
    tuple[str, str] | tuple[str, str, str] | tuple[str, ast.expr, _Scope] | None
)
# What an expression may evaluate to: a module (kind, name), or a container
# of them ("items-" + kind, name).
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
    # A class: what a ``parametrize`` of the class binds in its methods.
    parametrized: dict[str, _Value] = field(default_factory=dict)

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


def resolve_relative(package: str, level: int, module: str | None) -> str:
    """The absolute module of ``from <dots><module> import``."""
    parts = package.split(".") if package else []
    base = parts[: len(parts) - (level - 1)] if level > 1 else parts
    return ".".join([*base, *([module] if module else [])])


class _Binder(ast.NodeVisitor):
    """First pass over one file: scopes, where each node is evaluated, bindings."""

    def __init__(
        self,
        tree: ast.Module,
        target: Target,
        project: frozenset[str],
        package: str,
    ) -> None:
        self.target = target
        self.project = project
        self.package = package
        self.module_scope = _Scope(tree, None, "<module>")
        self.scope = self.module_scope
        self.scope_of: dict[ast.AST, _Scope] = {}
        self.parent_of: dict[ast.AST, ast.AST] = {}
        self._nonlocal: list[tuple[_Scope, str, _Value]] = []
        self.imported: set[str] = set()  # the names of the target imported
        # Imports that escape: in a class body that bind a module of the
        # target (or a package around it), and star imports from those.
        self.escaping_imports: list[tuple[_Scope, ast.AST]] = []
        # Lambdas given as ``ids`` of a parametrize: the values they get.
        self._ids_values: dict[int, _Value] = {}
        # Star imports from a scanned module: (scope, node, module).
        self.star_imports: list[tuple[_Scope, ast.AST, str]] = []
        # Loop and comprehension targets already bound to the elements.
        self._element_targets: set[int] = set()
        # The values of parametrizes whose parameter is not an argument of a
        # test function they decorate (a fixture may receive it): by node.
        self.unbound_parametrize: dict[int, tuple[ast.expr, _Scope]] = {}
        self.visit(tree)
        for scope, name, value in self._nonlocal:
            owner = self.enclosing(scope, name)
            owner.bindings.setdefault(name, []).append(value)
        # The names whose contents may have changed (or been handed on):
        # (the scope that owns the name, the name).
        self.changed: set[tuple[_Scope, str]] = set()
        self._find_changes(tree)

    def owner_of(self, scope: _Scope, name: str) -> _Scope | None:
        """The scope whose binding of `name` is the one `scope` reads, or
        None when it is bound nowhere in the file."""
        if name in scope.global_names:
            return self.module_scope
        if name in scope.nonlocal_names:
            return self.enclosing(scope, name)
        if name in scope.bindings:
            return scope
        parent = scope.parent
        while parent is not None:
            if not parent.is_class and name in parent.bindings:
                return parent
            parent = parent.parent
        return None

    def _change(self, node: ast.AST | None) -> None:
        """Note that the contents of the name `node` may change."""
        if isinstance(node, ast.Starred):
            node = node.value
        if isinstance(node, ast.Name):
            scope = self.scope_of.get(node)
            owner = self.owner_of(scope, node.id) if scope is not None else None
            if owner is not None:
                self.changed.add((owner, node.id))

    def _find_changes(self, tree: ast.Module) -> None:
        """Find every name that is changed (a method that changes it, an
        augmented assignment, an item set or deleted), handed to a call that
        is not known to leave it as it is, or kept by another name or a
        container. The changes are not followed: such a name is not known."""
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                self._find_call_changes(node)
            elif isinstance(node, ast.AugAssign):
                self._change(node.target)
                self._change(node.value)
            elif isinstance(node, ast.Subscript):
                if isinstance(node.ctx, ast.Store | ast.Del):
                    self._change(node.value)
            elif isinstance(
                node,
                ast.Assign
                | ast.AnnAssign
                | ast.NamedExpr
                | ast.Return
                | ast.Yield
                | ast.YieldFrom,
            ):
                self._change(node.value)
            elif isinstance(node, ast.Tuple | ast.List | ast.Set):
                for element in node.elts:
                    self._change(element)
            elif isinstance(node, ast.Dict):
                for element in node.values:
                    self._change(element)

    def _find_call_changes(self, node: ast.Call) -> None:
        function = node.func
        if isinstance(function, ast.Attribute):
            if function.attr in _CHANGING_METHODS:
                self._change(function.value)
            harmless = function.attr in _HARMLESS_METHODS
        else:
            harmless = (
                isinstance(function, ast.Name) and function.id in _HARMLESS_FUNCTIONS
            )
        if not harmless:
            for argument in node.args:
                self._change(argument)
            for keyword in node.keywords:
                self._change(keyword.value)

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
        parametrized: dict[str, list[_Value]] = {}
        if not isinstance(node, ast.Lambda):
            # The parametrize marks of the function and of the classes it is
            # a method of (pytest applies a class's marks to its methods).
            owners = [self._parametrized(node.decorator_list)]
            owner: _Scope | None = self.scope
            while owner is not None and owner.is_class:
                owners.append(owner.parametrized)
                owner = owner.parent
            given = {a.arg for a in _all_arguments(arguments)}
            for index, found in enumerate(owners):
                for name, value in found.items():
                    parametrized.setdefault(name, []).append(value)
                    # A parameter that a test does not take may reach it
                    # through a fixture, which is not followed.
                    if name not in given and (
                        index == 0 or node.name.startswith("test")
                    ):
                        assert value is not None
                        assert len(value) == 3
                        _, values, where = value
                        assert isinstance(values, ast.expr)
                        assert isinstance(where, _Scope)
                        self.unbound_parametrize[id(values)] = (values, where)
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
            # A parametrized argument gets the values of its parametrize only.
            values = parametrized.get(argument.arg, [None])
            inner.bindings.setdefault(argument.arg, []).extend(values)
        ids_value = self._ids_values.get(id(node))
        if ids_value is not None and arguments.args:
            inner.bindings[arguments.args[0].arg].append(ids_value)
        body: list[ast.AST] = (
            [node.body] if isinstance(node, ast.Lambda) else list(node.body)
        )
        self._visit_in(inner, body, node)

    def _parametrized(self, decorators: list[ast.expr]) -> dict[str, _Value]:
        """The parameters a ``parametrize`` of one name binds to the elements
        of its values (and the parameter of a lambda given as its ``ids``).
        An indirect one hands them to a fixture instead: not followed."""
        found: dict[str, _Value] = {}
        for decorator in decorators:
            names = _parametrize_name(decorator)
            if names is None or _indirect(decorator):
                continue
            assert isinstance(decorator, ast.Call)
            value: _Value = ("elements", decorator.args[1], self.scope)
            found[names] = value
            for keyword in decorator.keywords:
                if keyword.arg == "ids" and isinstance(keyword.value, ast.Lambda):
                    self._ids_values[id(keyword.value)] = value
        return found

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
        parametrized = self._parametrized(node.decorator_list)
        self._visit_in(self.scope, outer, node)
        self.bind(node.name, None)
        inner = self._enter(node)
        inner.parametrized = parametrized
        self._visit_in(inner, list(node.body), node)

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
            if isinstance(generator.target, ast.Name):
                self._element_targets.add(id(generator.target))
                where = inner if index else self.scope
                inner.bindings.setdefault(generator.target.id, []).append(
                    ("elements", generator.iter, where)
                )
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
        if name in self.target.modules:
            return (_TARGET, name)
        if name in self.target.outer:
            return (_OUTER, name)
        if name in self.project:
            return (_PROJECT, name)
        return None

    def _bind_import(self, node: ast.AST, name: str, value: _Value) -> None:
        if self.scope.is_class and value is not None and value[0] in {_TARGET, _OUTER}:
            self.escaping_imports.append((self.scope, node))
        self.bind(name, value)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".")[0]
            if self.target.covers(alias.name):
                self.imported.add(alias.name)
            if alias.asname:
                self._bind_import(node, alias.asname, self._module_value(alias.name))
            else:
                self._bind_import(node, top, self._module_value(top))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level:
            source = resolve_relative(self.package, node.level, node.module)
        else:
            source = node.module or ""
        for alias in node.names:
            name = f"{source}.{alias.name}"
            if alias.name == "*":
                if self.target.covers(source) or source in self.target.outer:
                    self.escaping_imports.append((self.scope, node))
                if source in self.project:
                    self.star_imports.append((self.scope, node, source))
                continue
            if self.target.covers(name):
                self.imported.add(name)
            value = self._module_value(name)
            if value is None and source in self.project:
                value = ("from", source, alias.name)
            self._bind_import(node, alias.asname or alias.name, value)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        if isinstance(node.target, ast.Name):
            self._element_targets.add(id(node.target))
            self.bind(node.target.id, ("elements", node.iter, self.scope))
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        if isinstance(node.target, ast.Name):
            self._element_targets.add(id(node.target))
            self.bind(node.target.id, ("elements", node.iter, self.scope))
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
        if (
            isinstance(node.ctx, ast.Store | ast.Del)
            and id(node) not in self._element_targets
        ):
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
class File:
    """One file to read: its name in reports, its module and its tree."""

    name: str
    module: str
    package: str
    tree: ast.Module
    binder: _Binder | None = None


@dataclass
class Uses:
    """What the files use of the target."""

    names: dict[str, set[str]] = field(default_factory=dict)  # name: the files
    escapes: Counter[tuple[str, str, int]] = field(default_factory=Counter)

    def files(self) -> set[str]:
        """The files that use a name of the target or hold an escape."""
        found = {file for files in self.names.values() for file in files}
        return found | {file for file, _, _ in self.escapes}

    def only(self, files: set[str]) -> Uses:
        """The uses and escapes of `files` alone."""
        kept = {name: found & files for name, found in self.names.items()}
        return Uses(
            {name: found for name, found in kept.items() if found},
            Counter({p: n for p, n in self.escapes.items() if p[0] in files}),
        )


class _Reader:
    """Reads every file; resolves names across them; finds the escapes."""

    def __init__(self, files: list[File], target: Target, *, read: bool = True) -> None:
        self.target = target
        self.files = {file.module: file for file in files}
        project = frozenset(self.files)
        for file in files:
            file.binder = _Binder(file.tree, target, project, file.package)
        self.uses = Uses()
        self._busy: set[object] = set()
        if read:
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

    def _tokens_of(self, file: File, value: _Value) -> set[_Token]:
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
        tokens = self.evaluate(file, first, second)
        if kind == "elements":
            return _elements(tokens)
        return tokens

    def _export(self, module: str, name: str) -> set[_Token]:
        """What the module-level name `name` of a scanned module may be."""
        if f"{module}.{name}" in self.files:
            return {(_PROJECT, f"{module}.{name}")}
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
            if kind in {_TARGET, _OUTER}:
                name = f"{module}.{attribute}"
                if name in self.target.modules:
                    found.add((_TARGET, name))
                elif name in self.target.outer:
                    found.add((_OUTER, name))
            else:
                found |= self._export(module, attribute)
        return found

    def evaluate(self, file: File, node: ast.AST, scope: _Scope) -> set[_Token]:
        """The modules (the target's, those around it, or the project's) that
        `node` may evaluate to."""
        key = ("node", id(node))
        if key in self._busy:
            return set()
        self._busy.add(key)
        try:
            return self._evaluate(file, node, scope)
        finally:
            self._busy.discard(key)

    def _evaluate(self, file: File, node: ast.AST, scope: _Scope) -> set[_Token]:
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
        return self._evaluate_container(file, node, scope)

    def _evaluate_container(
        self, file: File, node: ast.AST, scope: _Scope
    ) -> set[_Token]:
        """A tuple, list or set of modules, or an element taken from one."""
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            return {
                (f"items-{kind}", module)
                for element in node.elts
                for kind, module in self.evaluate(file, element, scope)
                if kind in {_TARGET, _OUTER, _PROJECT}
            }
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            return _elements(self.evaluate(file, node.value, scope))
        return set()

    def _leaks(self, module: str) -> bool:
        """Whether a scanned module binds a module of the target (or a package
        around it) at module level."""
        file = self.files.get(module)
        if file is None or file.binder is None:
            return False
        return any(
            kind in {_TARGET, _OUTER}
            for binding in file.binder.module_scope.bindings
            for kind, _ in self._export(module, binding)
        )

    def _live(self, tokens: set[_Token]) -> bool:
        return any(
            kind.removeprefix("items-") in {_TARGET, _OUTER} or self._leaks(module)
            for kind, module in tokens
        )

    # --- strings ---

    def strings(self, file: File, node: ast.AST, scope: _Scope) -> set[str] | None:
        """Every string `node` may evaluate to, or None when that is not known:
        a literal, an f-string, a ``+`` or a conditional of such, or a name
        bound to one of them, or to an element of a literal tuple, list, set
        or dict (keys) of them (iterated by a loop, a comprehension or a
        parametrize)."""
        key = ("strings", id(node))
        if key in self._busy:
            return None
        self._busy.add(key)
        try:
            found = self._strings(file, node, scope)
        finally:
            self._busy.discard(key)
        return None if found is None or len(found) > _MANY else found

    def _strings(self, file: File, node: ast.AST, scope: _Scope) -> set[str] | None:
        assert file.binder is not None
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else None
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            values = self._lookup(file.binder, scope, node.id)
            return self._value_strings(file, values, elements=False)
        if isinstance(node, ast.IfExp):
            parts = [[node.body], [node.orelse]]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = [[node.left, node.right]]
        elif isinstance(node, ast.JoinedStr):
            parts = [list(node.values)]
        else:
            return None
        # Each list of parts is joined; the lists are alternatives.
        found: set[str] = set()
        for joined in parts:
            texts = {""}
            for part in joined:
                more = self._part_strings(file, part, scope)
                if more is None:
                    return None
                texts = {a + b for a in texts for b in more}
            found |= texts
        return found

    def _part_strings(
        self, file: File, part: ast.AST, scope: _Scope
    ) -> set[str] | None:
        if not isinstance(part, ast.FormattedValue):
            return self.strings(file, part, scope)
        if part.conversion != -1 or part.format_spec is not None:
            return None
        return self.strings(file, part.value, scope)

    def _value_strings(
        self, file: File, values: list[_Value], *, elements: bool
    ) -> set[str] | None:
        """The strings that the bindings `values` may hold (or, with
        `elements`, the strings their elements may be)."""
        found: set[str] = set()
        for value in values:
            if value is None or len(value) == 2:
                return None
            kind, first, second = value
            if kind == "from":
                more = self._export_strings(str(first), str(second), elements=elements)
            else:
                assert isinstance(first, ast.expr)
                assert isinstance(second, _Scope)
                if kind == "elements" and elements:
                    return None
                if kind == "elements" or elements:
                    more = self.element_strings(file, first, second)
                else:
                    more = self.strings(file, first, second)
            if more is None:
                return None
            found |= more
        return found

    def _export_strings(
        self, module: str, name: str, *, elements: bool
    ) -> set[str] | None:
        file = self.files.get(module)
        key = ("export-strings", module, name, elements)
        if file is None or file.binder is None or key in self._busy:
            return None
        self._busy.add(key)
        try:
            if elements and self._changed(file, file.binder.module_scope, name):
                return None
            values = file.binder.module_scope.bindings.get(name, [None])
            return self._value_strings(file, values, elements=elements)
        finally:
            self._busy.discard(key)

    @staticmethod
    def _changed(file: File, scope: _Scope, name: str) -> bool:
        """Whether the contents of `name`, as `scope` reads it, may have
        changed: a mutated or passed collection is not known."""
        assert file.binder is not None
        owner = file.binder.owner_of(scope, name)
        return owner is not None and (owner, name) in file.binder.changed

    def element_strings(
        self, file: File, node: ast.AST, scope: _Scope
    ) -> set[str] | None:
        """Every string an element of `node` may be, or None when not known."""
        assert file.binder is not None
        found: set[str] = set()
        if isinstance(node, ast.Tuple | ast.List | ast.Set | ast.Dict):
            elements = node.keys if isinstance(node, ast.Dict) else node.elts
            for element in elements:
                if element is None or isinstance(element, ast.Starred):
                    return None
                more = self.strings(file, element, scope)
                if more is None:
                    return None
                found |= more
            return found
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            # A collection that may have changed is not known (None).
            values = (
                [None]
                if self._changed(file, scope, node.id)
                else self._lookup(file.binder, scope, node.id)
            )
            return self._value_strings(file, values, elements=True)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"list", "tuple", "set", "sorted", "frozenset"}
            and len(node.args) == 1
            and not node.keywords
        ):
            return self.element_strings(file, node.args[0], scope)
        return None

    def _could_reach(self, node: ast.AST) -> bool:
        """Whether a dotted path whose strings are not known may lead into the
        target: the text it surely starts with may start a path into the
        target, or the module (or object) that text names leads, through
        modules held as attributes, to a module of the target."""
        start = _known_start(node)
        prefix = f"{self.target.prefix}."
        if prefix.startswith(start) or start.startswith(prefix):
            return True
        found = _walk(start.rpartition(".")[0])
        return found is None or _holds_a_module(found, self.target.modules)

    # --- uses ---

    def _use(self, file: File, name: str) -> None:
        self.uses.names.setdefault(name, set()).add(file.name)

    def _use_attribute(self, file: File, kind: str, module: str, name: str) -> None:
        """An attribute `name` read from `module`: a use of the target when the
        module is one of it, or when it leads into it from a package around
        it (``uiprobe._clishared``)."""
        dotted = f"{module}.{name}"
        if kind == _TARGET or (kind == _OUTER and self.target.covers(dotted)):
            self._use(file, dotted)

    def _escape(self, file: File, scope: _Scope, node: ast.AST) -> None:
        line = getattr(node, "lineno", 0)
        self.uses.escapes[file.name, scope.qualname, line] += 1

    def _dotted_path(self, path: str) -> list[str] | None:
        """The names of the target a dotted path reaches, walked for real:
        import the longest module it starts with, then read each further
        part; each part read from a module of the target is a name. None when
        the walk fails before the last part (the last may be missing: a new
        attribute)."""
        parts = path.split(".")
        for end in range(len(parts), 0, -1):
            try:
                found: object = importlib.import_module(".".join(parts[:end]))
            except ImportError:
                continue
            break
        else:
            return None
        reached = []
        if end == len(parts) and path in self.target.modules:
            # The path names a module of the target: it is replaced.
            reached.append(path)
        for index in range(end, len(parts)):
            if isinstance(found, types.ModuleType) and (
                found.__name__ in self.target.modules
                or self.target.covers(f"{found.__name__}.{parts[index]}")
            ):
                reached.append(f"{found.__name__}.{parts[index]}")
            try:
                found = getattr(found, parts[index])
            except AttributeError:
                if index == len(parts) - 1:
                    break
                return None
        return reached

    def _read(self, file: File) -> None:
        binder = file.binder
        assert binder is not None
        for name in binder.imported:
            self._use(file, name)
        for scope, node in binder.escaping_imports:
            self._escape(file, scope, node)
        for scope, node, module in binder.star_imports:
            if self._leaks(module):
                self._escape(file, scope, node)
        self._read_unbound_parametrizes(file)
        for node in ast.walk(file.tree):
            scope = binder.scope_of.get(node)
            if scope is None:
                continue
            if isinstance(node, ast.Attribute):
                for kind, module in self.evaluate(file, node.value, scope):
                    self._use_attribute(file, kind, module, node.attr)
            elif _attribute_call(node):
                assert isinstance(node, ast.Call)
                self._read_call(file, node, scope)
            if isinstance(node, _VALUES) or _is_getattr(node):
                tokens = self.evaluate(file, node, scope)
                modules = {t for t in tokens if not t[0].startswith("items-")}
                items = tokens - modules
                if (self._live(modules) and not self._followed(file, node, scope)) or (
                    self._live(items) and not self._iterated(file, node, scope)
                ):
                    self._escape(file, scope, node)

    def _read_unbound_parametrizes(self, file: File) -> None:
        """A parameter that a test does not take, and that holds a module (or
        a container of them), may reach the test through a fixture: escape."""
        assert file.binder is not None
        for values, scope in file.binder.unbound_parametrize.values():
            if self._live(self.evaluate(file, values, scope)):
                self._escape(file, scope, values)

    def _followed(self, file: File, node: ast.AST, scope: _Scope) -> bool:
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
        if isinstance(parent, ast.Tuple | ast.List | ast.Set):
            # An element: the container is checked in its turn.
            return any(element is node for element in parent.elts)
        return False

    def _iterated(self, file: File, node: ast.AST, scope: _Scope) -> bool:
        """Whether a container of modules is used only in a way read here:
        kept in a name, iterated by a loop, a comprehension or a parametrize
        of one name, or indexed."""
        assert file.binder is not None
        parent = file.binder.parent_of.get(node)
        if isinstance(parent, ast.Assign | ast.AnnAssign | ast.NamedExpr):
            return parent.value is node and _plain_binding(parent, scope)
        if isinstance(parent, ast.For | ast.AsyncFor | ast.comprehension):
            return parent.iter is node and isinstance(parent.target, ast.Name)
        if isinstance(parent, ast.Subscript):
            return parent.value is node
        if isinstance(parent, ast.Call):
            # A parametrize of one name that decorates a function or a class
            # (its parameter is bound in the function, or in the methods);
            # in any other place (``pytestmark``, an indirect one) the
            # elements are not followed.
            owner = file.binder.parent_of.get(parent)
            return (
                _parametrize_name(parent) is not None
                and len(parent.args) > 1
                and parent.args[1] is node
                and not _indirect(parent)
                and isinstance(
                    owner, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
                )
                and parent in owner.decorator_list
            )
        return False

    def _read_paths(
        self, file: File, call: ast.Call, scope: _Scope, paths: set[str]
    ) -> None:
        """The names that dotted paths given to monkeypatch reach; a path
        that cannot be walked is an escape (counted once for the call)."""
        failed = False
        for path in sorted(paths):
            reached = self._dotted_path(path)
            failed = failed or reached is None
            for name in reached or ():
                self._use(file, name)
        if failed:
            self._escape(file, scope, call)

    def _read_call(self, file: File, call: ast.Call, scope: _Scope) -> None:
        keywords = {k.arg: k.value for k in call.keywords if k.arg is not None}
        target = call.args[0] if call.args else keywords.get("target")
        if target is None:
            return
        dotted = _literal(target)
        if dotted is not None:
            # monkeypatch's dotted form: "package.module.name".
            if isinstance(call.func, ast.Attribute):
                self._read_paths(file, call, scope, {dotted})
            return
        tokens = self.evaluate(file, target, scope)
        if not self._live(tokens):
            if isinstance(call.func, ast.Attribute) and _dotted_form(call):
                # A dotted path that is not a literal: its strings, if known.
                paths = self.strings(file, target, scope)
                if paths is not None:
                    self._read_paths(file, call, scope, paths)
                elif self._could_reach(target):
                    self._escape(file, scope, call)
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
            self._use_attribute(file, kind, module, attribute)


def _dotted_form(call: ast.Call) -> bool:
    """Whether a ``setattr`` or ``delattr`` method call (monkeypatch's) is
    given a dotted path: setattr without a value besides the path's, delattr
    without a name."""
    if any(isinstance(argument, ast.Starred) for argument in call.args):
        return False
    keywords = {keyword.arg for keyword in call.keywords}
    assert isinstance(call.func, ast.Attribute)
    if call.func.attr == "setattr":
        return len(call.args) < 3 and "value" not in keywords
    return len(call.args) < 2 and "name" not in keywords


def _known_start(node: ast.AST) -> str:
    """The text that a string expression surely starts with."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        return _known_start(node.values[0])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _known_start(node.left)
    return ""


def _walk(path: str) -> object | None:
    """The object a dotted path stands for (the longest importable module,
    then attributes), or None when it cannot be walked. The empty path
    cannot."""
    if not path:
        return None
    parts = path.split(".")
    for end in range(len(parts), 0, -1):
        try:
            found: object = importlib.import_module(".".join(parts[:end]))
        except ImportError:
            continue
        for part in parts[end:]:
            if not hasattr(found, part):
                return None
            found = getattr(found, part)
        return found
    return None


def _holds_a_module(found: object, modules: frozenset[str]) -> bool:
    """Whether `found` is one of `modules`, or leads to one through modules
    held as attributes (followed as far as they go)."""
    seen: set[int] = set()
    todo = [found]
    while todo:
        value = todo.pop()
        if id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, types.ModuleType) and value.__name__ in modules:
            return True
        attributes = getattr(value, "__dict__", None)
        if isinstance(attributes, dict):
            todo += [v for v in attributes.values() if isinstance(v, types.ModuleType)]
    return False


def _elements(tokens: set[_Token]) -> set[_Token]:
    """What an element of the containers in `tokens` may be."""
    return {
        (kind.removeprefix("items-"), module)
        for kind, module in tokens
        if kind.startswith("items-")
    }


def _parametrize_name(node: ast.AST) -> str | None:
    """The one parameter of ``pytest.mark.parametrize("name", values)``."""
    if not (isinstance(node, ast.Call) and len(node.args) >= 2):
        return None
    function = node.func
    if not (isinstance(function, ast.Attribute) and function.attr == "parametrize"):
        return None
    name = _literal(node.args[0])
    if name is None or "," in name or not name.strip().isidentifier():
        return None
    return name.strip()


def _indirect(node: ast.AST) -> bool:
    """Whether a parametrize call hands its values to fixtures."""
    return isinstance(node, ast.Call) and any(
        keyword.arg == "indirect" for keyword in node.keywords
    )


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


def _is_absence_check(file: File, call: ast.Call) -> bool:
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


def module_of(path: Path) -> tuple[str, str]:
    """The dotted module of a file under src/ or tests/, and its package."""
    relative = path.relative_to(SRC if path.is_relative_to(SRC) else ROOT)
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
        return ".".join(parts), ".".join(parts)
    return ".".join(parts), ".".join(parts[:-1])


def read_files(target: Target, files: list[File]) -> Uses:
    """Read the uses of `target` in `files` together."""
    return _Reader(files, target).uses


def read(target: Target, source: str, **others: str) -> Uses:
    """Read the uses of `target` in one piece of source (file ``<test>``,
    module ``probe``), with other modules given by name."""
    files = [File("<test>", "probe", "", ast.parse(source))]
    files += [
        File(module, module, module.rpartition(".")[0], ast.parse(text))
        for module, text in others.items()
    ]
    return read_files(target, files)


def _files(paths: list[Path]) -> list[File]:
    files = []
    for path in sorted(paths):
        module, package = module_of(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        files.append(File(path.relative_to(ROOT).as_posix(), module, package, tree))
    return files


def names_used(target: Target, paths: list[Path]) -> Uses:
    """Each name of `target` the files use, with the files, and the escapes."""
    return read_files(target, _files(paths))


# Calls that import a module named by a string.
_DYNAMIC_IMPORTS = frozenset({"import_module", "__import__", "importorskip"})
# The mark of a name that is not known from there on.
UNKNOWN = "*"


def imports_of(files: list[File]) -> dict[tuple[str, str], set[str]]:
    """What each file (by module and package) imports: the modules and the
    names of its import statements (absolute), and the modules it imports by
    a string (``importlib.import_module``, ``__import__``,
    ``pytest.importorskip``). Those strings are worked out as the dotted
    paths given to monkeypatch are; one that is not is given as the text it
    surely starts with, followed by `UNKNOWN`."""
    reader = _Reader(files, Target("", frozenset(), frozenset()), read=False)
    found: dict[tuple[str, str], set[str]] = {}
    for file in files:
        assert file.binder is not None
        names = found.setdefault((file.module, file.package), set())
        for node in ast.walk(file.tree):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                source = (
                    resolve_relative(file.package, node.level, node.module)
                    if node.level
                    else node.module or ""
                )
                names.add(source)
                names |= {f"{source}.{alias.name}" for alias in node.names}
            elif _dynamic_import(node):
                assert isinstance(node, ast.Call)
                names |= _imported_by_name(reader, file, node)
    return found


def _dynamic_import(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    if isinstance(function, ast.Attribute):
        return function.attr in _DYNAMIC_IMPORTS
    return isinstance(function, ast.Name) and function.id in _DYNAMIC_IMPORTS


def _imported_by_name(reader: _Reader, file: File, call: ast.Call) -> set[str]:
    assert file.binder is not None
    keywords = {k.arg: k.value for k in call.keywords if k.arg is not None}
    name = call.args[0] if call.args else keywords.get("name")
    scope = file.binder.scope_of.get(call)
    if name is None or scope is None:
        return {UNKNOWN}
    found = reader.strings(file, name, scope)
    if found is None:
        start = _known_start(name)
        return {UNKNOWN if start.startswith(".") else start + UNKNOWN}
    if any(text.startswith(".") for text in found):
        return {UNKNOWN}  # relative to a package given apart
    return found


def module_imports(paths: list[Path]) -> dict[tuple[str, str], set[str]]:
    """`imports_of` the files at `paths`."""
    return imports_of(_files(paths))


def may_be_in(name: str, package: str) -> bool:
    """Whether an imported `name` (as `imports_of` gives it) is, or may be, in
    `package`: a string not worked out whose known start may begin it."""
    known = name.split(UNKNOWN)[0]
    if UNKNOWN in name:
        return package.startswith(known) or known.startswith(package)
    return name.split(".")[0] == package


def files_of(paths: list[Path], *others: File) -> list[File]:
    """The files at `paths`, with `others`, to be read together."""
    return [*_files(paths), *others]


def string_imports(files: list[File], package: str) -> Counter[tuple[str, str]]:
    """The calls that import by a string that is, or may be, in `package`,
    counted by (file, enclosing scope). `imports_of` gives the names of a
    whole file, so one more such call would not show there."""
    reader = _Reader(files, Target("", frozenset(), frozenset()), read=False)
    found: Counter[tuple[str, str]] = Counter()
    for file in files:
        assert file.binder is not None
        for node in ast.walk(file.tree):
            if not _dynamic_import(node):
                continue
            assert isinstance(node, ast.Call)
            imported = _imported_by_name(reader, file, node)
            if any(may_be_in(name, package) for name in imported):
                found[file.name, file.binder.scope_of[node].qualname] += 1
    return found


# Methods of the interpreter's table of modules that take one out of it.
_TAKING_METHODS = frozenset({"get", "pop", "setdefault", "__getitem__"})


def loaded_modules(files: list[File], package: str) -> Counter[tuple[str, str]]:
    """The places that take a module of `package` out of the interpreter's
    table by a literal key, counted by (file, enclosing scope):
    ``<anything>.modules[KEY]`` (read, stored or deleted), and ``get``, ``pop``,
    ``setdefault`` and ``__getitem__`` with that key, also on a ``modules``
    imported from sys. What is then read from the module is not followed. A
    key that is no literal is a name put together at run time: it is not
    counted."""
    if any(file.binder is None for file in files):
        _Reader(files, Target("", frozenset(), frozenset()), read=False)
    found: Counter[tuple[str, str]] = Counter()
    for file in files:
        assert file.binder is not None
        nodes = list(ast.walk(file.tree))
        imported = {
            alias.asname or alias.name
            for node in nodes
            if isinstance(node, ast.ImportFrom) and node.module == "sys"
            for alias in node.names
            if alias.name == "modules"
        }
        for node in nodes:
            table, key = None, None
            if isinstance(node, ast.Subscript):
                table, key = node.value, node.slice
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _TAKING_METHODS
                and node.args
            ):
                table, key = node.func.value, node.args[0]
            name = _literal(key)
            if name is None or name.split(".")[0] != package:
                continue
            if (isinstance(table, ast.Attribute) and table.attr == "modules") or (
                isinstance(table, ast.Name) and table.id in imported
            ):
                found[file.name, file.binder.scope_of[node].qualname] += 1
    return found


def _format_attributes(text: str) -> set[str]:
    """The attributes that `text`, used as a format string, reads: those of
    each replacement field, also of one inside a format spec. What stands in
    square brackets is an item. A text that is no format string reads none."""
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError:
        return set()
    found: set[str] = set()
    for _, field_name, spec, _ in parsed:
        if field_name is not None:
            found |= set(re.sub(r"\[[^\]]*\]", "", field_name).split(".")[1:])
        if spec:
            found |= _format_attributes(spec)
    return found - {""}


def mentioned_names(source: str) -> set[str]:
    """Every name that `source` may read as an attribute of some object: each
    attribute, the first part of each string that is an identifier or
    identifiers joined by dots (as getattr, setattr, patches and attrgetter
    take them), and the attributes of each string's replacement fields (as
    format takes them)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found |= _format_attributes(node.value)
            parts = node.value.split(".")
            if all(part.isidentifier() for part in parts):
                found.add(parts[0])
    return found


# The files that import PROGRAMS or PACKAGES of tests/test_version.py, with why.
VERSION_TABLE_USERS = {
    "tests/test_clishared_names_used.py": "the versions its escape reaches",
    "tests/test_stateset_names_used.py": "the package its escape reaches",
    "tests/test_uidrive_names_used.py": "the package its escape reaches",
}


# The test modules that tests/test_version.py imports, with why each is handed
# no package of the tables: what such a module reads from one is not seen. It
# imports none so far.
VERSION_TEST_IMPORTS: dict[str, str] = {}


def imported_test_modules(file: File) -> set[str]:
    """The modules of the tests that `file` imports, wherever the import
    stands: by a statement, or by a string that may name one. A name imported
    from a module is that module's child where the checkout has one by that
    name, and else stands for the module itself."""
    reader = _Reader([file], Target("", frozenset(), frozenset()), read=False)
    found: set[str] = set()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if node.level:
                source = resolve_relative(file.package, node.level, node.module)
            for alias in node.names:
                child = f"{source}.{alias.name}"
                place = ROOT.joinpath(*child.split("."))
                is_module = alias.name != "*" and (
                    place.is_dir() or place.with_suffix(".py").is_file()
                )
                found.add(child if is_module else source)
        elif _dynamic_import(node):
            assert isinstance(node, ast.Call)
            found |= _imported_by_name(reader, file, node)
    return {name for name in found if may_be_in(name, "tests")}


def takes_version_tables(file: File) -> bool:
    """Whether `file` imports PROGRAMS or PACKAGES from tests.test_version or
    from a module of VERSION_TABLE_USERS (which import them on), or
    tests.test_version itself."""
    module = "tests.test_version"
    sources = {module}
    sources |= {p.removesuffix(".py").replace("/", ".") for p in VERSION_TABLE_USERS}
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Import):
            if any(alias.name == module for alias in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if node.level:
                source = resolve_relative(file.package, node.level, node.module)
            for alias in node.names:
                if f"{source}.{alias.name}" == module or (
                    source in sources and alias.name in {"PROGRAMS", "PACKAGES", "*"}
                ):
                    return True
    return False


def not_promised(
    uses: Uses, promised: frozenset[str], source: tuple[str, ...]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The names used that are not promised, and the names the source (files
    under src/) uses that are not on the list of the source's names; each with
    the files that use it."""
    missing = {
        name: sorted(files)
        for name, files in uses.names.items()
        if name not in promised
    }
    in_source = {
        name: sorted(files)
        for name, files in uses.names.items()
        if name not in source and any(file.startswith("src/") for file in files)
    }
    return missing, in_source


def wrong_escapes(
    found: Counter[tuple[str, str, int]],
    listed: Escapes,
    promised: frozenset[str],
) -> dict[object, object]:
    """How the escapes found differ from the listed ones: the places and
    counts ("counts": found, listed), and each place whose names reached,
    worked out again, differ from those listed or are not all promised."""
    wrong: dict[object, object] = {}
    counts = {place: count for place, (count, _, _) in listed.items()}
    if dict(found) != counts:
        wrong["counts"] = (dict(found), counts)
    for place, (_, reached, work_out) in listed.items():
        again = work_out()
        if reached != again or not set(reached) <= promised:
            wrong[place] = {"listed": reached, "worked out": again}
    return wrong


def names(uses: Uses) -> set[str]:
    return set(uses.names)


def escapes(uses: Uses) -> dict[tuple[str, int], int]:
    """The escapes of the probe source: (scope, line): how many."""
    return {
        (scope, line): count
        for (file, scope, line), count in uses.escapes.items()
        if file == "<test>"
    }
