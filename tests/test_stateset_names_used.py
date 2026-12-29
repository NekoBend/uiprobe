"""Every stateset name the other packages use is on stateset's promised list.

stateset keeps the list of the names that the tools built on it use
(`SOURCE` and `TESTS` in tests/stateset/test_promised_names.py) and checks that
each one exists. This test reads the source of the packages on stateset and
every test outside tests/stateset, tests/adbwire and tests/adbguest with ast,
and checks that each stateset name they use is on that list, and each one their
source uses is on its list of the source's names (`SOURCE`).

The reader (tests/names_reader.py, with stateset as its target) fails closed:
a use of a stateset module that it cannot follow is an escape, and the
escapes must be exactly those in `ESCAPES`, which names what each one reaches
and works those names out again from the test's own data. The paths that
tests/test_old_names.py looks up from its tables are checked against the list
too. What an import by a string reads is not followed, so each call that may
import stateset that way is counted by where it is.
"""

from __future__ import annotations

import ast
import functools
import re
from typing import TYPE_CHECKING

import pytest

from tests import names_reader
from tests.names_reader import ROOT, SRC, Escapes, Uses
from tests.stateset.test_promised_names import SOURCE, TESTS
from tests.test_layer_moves import APPS_RE_EXPORTS, LAUNCH_RE_EXPORTS
from tests.test_old_names import BASE, NOT_API, OLD_NAMES, is_gone
from tests.test_version import PROGRAMS

if TYPE_CHECKING:
    from collections import Counter
    from pathlib import Path

# (file, enclosing scope): how many calls there import by a string that may
# be the package, and why.
type Sites = dict[tuple[str, str], tuple[int, str]]

PROMISED = frozenset({*SOURCE, *TESTS})
# The packages that use stateset. adbwire and adbguest are not among them: they
# sit below stateset and import nothing of it (tests/test_layers.py), so their
# tests are left out.
USERS = ("uicrawl", "uidrive")
STATESET = names_reader.target("stateset")
VERSION_TESTS = ROOT / "tests" / "test_version.py"


def _apps_re_exports() -> tuple[str, ...]:
    """What test_apps_re_exports_the_screen_names reads from stateset.apps."""
    return tuple(sorted(f"stateset.apps.{name}" for name in APPS_RE_EXPORTS))


def _launch_re_exports() -> tuple[str, ...]:
    """What test_launch_re_exports_the_launcher_parsers reads from
    stateset.launch."""
    return tuple(sorted(f"stateset.launch.{name}" for name in LAUNCH_RE_EXPORTS))


# Names that the files below mention and that stateset has too, but that are no use
# of it, with why. None so far.
NOT_A_USE: dict[str, str] = {}


def _stateset_of_the_programs(*sources: str) -> tuple[str, ...]:
    """What may be read from the stateset package held in PROGRAMS and PACKAGES:
    every name of it that tests/test_version.py, the files that import those
    tables (and `sources`) mention, on whatever object."""
    paths = [VERSION_TESTS, *(ROOT / p for p in names_reader.VERSION_TABLE_USERS)]
    texts = [*(p.read_text(encoding="utf-8") for p in paths), *sources]
    mentioned = set().union(*map(names_reader.mentioned_names, texts))
    package = PROGRAMS["stateset"][0]
    return tuple(
        sorted(
            f"stateset.{name}"
            for name in mentioned.difference(NOT_A_USE)
            # A submodule is an attribute only once something imported it.
            if hasattr(package, name) or f"stateset.{name}" in STATESET.modules
        )
    )


# Each place where a stateset module escapes the reader: (file, scope, line),
# with how many escapes it holds, the stateset names reached there, and how to
# work those names out from the test's own data (compared with them).
ESCAPES: Escapes = {
    # The names to read are those of a tuple of another scope.
    ("tests/test_layer_moves.py", "test_apps_re_exports_the_screen_names", 246): (
        1,
        (
            "stateset.apps.HOME_COMMAND",
            "stateset.apps.LAUNCHER_CATEGORY",
            "stateset.apps.MULTIPLE_DISPLAYS_WARNING",
            "stateset.apps.SCREENSHOT_TIMEOUT",
            "stateset.apps._png_error",
            "stateset.apps._stock_screenshot",
        ),
        _apps_re_exports,
    ),
    ("tests/test_layer_moves.py", "test_launch_re_exports_the_launcher_parsers", 253): (
        1,
        (
            "stateset.launch._CLASS_NAME",
            "stateset.launch._MAX_CLASS_NAME",
            "stateset.launch._RESOLVE_INFO",
            "stateset.launch._home_package",
            "stateset.launch._is_component",
            "stateset.launch._launcher_component",
        ),
        _launch_re_exports,
    ),
    # The stateset package is kept in a tuple inside a dict of the programs.
    ("tests/test_version.py", "<module>", 54): (
        1,
        ("stateset.__name__", "stateset.__version__"),
        _stateset_of_the_programs,
    ),
}


def read(source: str, **others: str) -> Uses:
    """Read the stateset uses of one piece of source (file ``<test>``, module
    ``probe``), with other modules given by name."""
    return names_reader.read(STATESET, source, **others)


def users_files() -> list[Path]:
    """The source of the packages on stateset and every test outside
    tests/stateset, tests/adbwire and tests/adbguest."""
    files = [path for package in USERS for path in (SRC / package).rglob("*.py")]
    missing = [p for p in USERS if not any(f.is_relative_to(SRC / p) for f in files)]
    assert not missing, f"no source found for {missing}"
    tests = ROOT / "tests"
    left_out = [tests / name for name in ("stateset", "adbwire", "adbguest")]
    files += [
        path
        for path in tests.rglob("*.py")
        if not any(path.is_relative_to(folder) for folder in left_out)
    ]
    return files


def old_names_paths() -> set[str]:
    """The stateset paths that tests/test_old_names.py needs to resolve: the new
    names of its table, and the names of the tree before the split that it
    looks for at an stateset module (in
    `test_every_public_name_of_the_base_still_has_a_place`)."""
    table = dict(OLD_NAMES)
    needed = {new for _, new in OLD_NAMES if new and new.split(".")[0] == "stateset"}
    for module, names in BASE.items():
        if module == NOT_API[0] or module.startswith(NOT_API[0] + "."):
            continue
        target = table.get(module) if is_gone(module) else module
        if target is None or target.split(".")[0] != "stateset":
            continue
        needed |= {
            f"{target}.{name}" for name in names if f"{module}.{name}" not in table
        }
    return needed


def test_every_stateset_name_used_is_promised() -> None:
    used = users_uses().names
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
    escapes = users_uses().escapes
    listed = {place: count for place, (count, _, _) in ESCAPES.items()}
    assert dict(escapes) == listed
    for place, (_, reached, work_out) in ESCAPES.items():
        # The names reached there, worked out again, are exactly those listed.
        assert reached == work_out(), place
        assert set(reached) <= PROMISED, place


def test_the_paths_of_the_old_names_table_are_promised() -> None:
    paths = old_names_paths()
    assert len(paths) > 50
    assert sorted(paths - PROMISED) == []


# The tests of the packages below stateset.
LOWER_TESTS = (ROOT / "tests" / "adbwire", ROOT / "tests" / "adbguest")
# Any mention of stateset as a word: an import, a string, a dotted path.
_MENTION = re.compile(r"\bstateset\b")

# The calls that import by a string that may be stateset, with the reason. A
# string that is not worked out cannot be shown not to be it, so each call is
# counted by where it is: in the source and the tests that are checked above,
# and in the tests below stateset.
USER_STRING_IMPORTS: Sites = {
    ("tests/names_reader.py", "_Reader._dotted_path"): (
        1,
        "the parts of a dotted path walked",
    ),
    ("tests/names_reader.py", "_walk"): (
        1,
        "the parts of a dotted path walked",
    ),
    (
        "tests/test_address_variables_cli.py",
        "test_every_program_connects_where_the_variable_says",
    ): (
        1,
        "the command line of each program",
    ),
    ("tests/test_clishared_promised_names.py", "_resolve"): (
        1,
        "the names of a promised list",
    ),
    ("tests/test_doc_examples.py", "test_every_import_of_an_example_exists"): (
        2,
        "what the examples of the docs import",
    ),
    ("tests/test_exit_codes.py", "error_classes"): (
        1,
        "every module of the source",
    ),
    ("tests/test_exit_codes.py", "test_every_program_reports_a_class_by_the_table"): (
        1,
        "the command line of each program",
    ),
    ("tests/test_layers.py", "test_adbguest_modules_import_without_uiprobe"): (
        1,
        "the modules of adbguest",
    ),
    ("tests/test_layers.py", "test_adbwire_modules_import_without_uiprobe"): (
        1,
        "the modules of adbwire",
    ),
    ("tests/test_layers.py", "test_each_stateset_module_can_be_imported_first"): (
        1,
        "each module of stateset",
    ),
    ("tests/test_layers.py", "test_each_uicrawl_module_can_be_imported_first"): (
        1,
        "each module of uicrawl",
    ),
    ("tests/test_layers.py", "test_each_uidrive_module_can_be_imported_first"): (
        1,
        "each module of uidrive",
    ),
    (
        "tests/test_layers.py",
        "test_stateset_modules_import_with_the_send_and_above_modules_blocked",
    ): (
        1,
        "the modules of stateset",
    ),
    (
        "tests/test_layers.py",
        "test_the_command_lines_import_with_the_other_command_lines_blocked",
    ): (
        3,
        "each command line and its package",
    ),
    (
        "tests/test_layers.py",
        "test_uidrive_modules_import_with_the_send_and_above_modules_blocked",
    ): (
        1,
        "the modules of uidrive",
    ),
    ("tests/test_old_names.py", "is_gone"): (
        1,
        "a module of the old names table",
    ),
    ("tests/test_old_names.py", "resolve"): (
        1,
        "a path of the old names table",
    ),
    (
        "tests/test_old_names.py",
        "test_every_public_name_of_the_base_still_has_a_place",
    ): (
        1,
        "the modules of the tree before the split",
    ),
    ("tests/test_packages.py", "test_all_packages_load_in_several_orders"): (
        1,
        "every package",
    ),
    ("tests/test_packages.py", "test_each_package_offers_the_errors_of_its_api"): (
        1,
        "each package, for its errors",
    ),
    ("tests/test_packages.py", "test_every_package_loads_after_any_other"): (
        1,
        "every package",
    ),
    ("tests/test_packages.py", "test_input_failed_is_one_class_everywhere"): (
        1,
        "stateset itself, for InputFailedError",
    ),
    ("tests/test_type_hints.py", "public_callables"): (
        1,
        "the public modules of the packages",
    ),
    (
        "tests/uicrawl/crawl/test_api.py",
        "test_only_the_listed_action_types_exist.<setcomp>",
    ): (
        1,
        "the modules of uicrawl.crawl",
    ),
    (
        "tests/uicrawl/test_address_variables_cli.py",
        "test_every_program_connects_where_the_variable_says",
    ): (
        1,
        "the command line of each program",
    ),
    ("tests/uicrawl/test_doc_examples.py", "test_every_import_of_an_example_exists"): (
        2,
        "what the examples of the docs import",
    ),
    ("tests/uicrawl/test_exit_codes.py", "error_classes"): (
        2,
        "every package and module of the source",
    ),
    (
        "tests/uicrawl/test_layers.py",
        "test_each_uicrawl_module_can_be_imported_first",
    ): (
        1,
        "each module of uicrawl",
    ),
    (
        "tests/uicrawl/test_layers.py",
        "test_the_command_lines_import_with_the_other_command_lines_blocked",
    ): (
        1,
        "each command line",
    ),
    ("tests/uicrawl/test_packages.py", "test_all_packages_load_in_several_orders"): (
        1,
        "every package",
    ),
    ("tests/uicrawl/test_packages.py", "test_every_package_loads_after_any_other"): (
        1,
        "every package",
    ),
    ("tests/uidrive/test_doc_examples.py", "test_every_import_of_an_example_exists"): (
        2,
        "what the examples of uidrive's docs import",
    ),
    (
        "tests/uidrive/test_errors.py",
        "test_uidrive_defines_exactly_these_exception_classes",
    ): (
        1,
        "every module of uidrive",
    ),
    ("tests/uidrive/test_exit_codes.py", "error_classes"): (
        2,
        "the packages it lists, stateset among them, and their modules",
    ),
    (
        "tests/uidrive/test_layers.py",
        "test_each_uidrive_module_can_be_imported_first",
    ): (
        1,
        "each module of uidrive",
    ),
    (
        "tests/uidrive/test_layers.py",
        "test_the_command_line_imports_with_the_other_command_lines_blocked",
    ): (
        1,
        "the command line modules of uidrive",
    ),
    (
        "tests/uidrive/test_layers.py",
        "test_the_modules_below_the_command_line_load_without_any",
    ): (
        1,
        "the modules of uidrive below its command line",
    ),
    ("tests/uidrive/test_packages.py", "test_all_packages_load_in_several_orders"): (
        1,
        "the packages it lists, stateset among them",
    ),
    (
        "tests/uidrive/test_packages.py",
        "test_the_package_loads_before_and_after_each_other",
    ): (
        1,
        "uidrive and one other package, stateset among them",
    ),
    ("tests/uidrive/test_promised_names.py", "_resolve"): (
        1,
        "the names of uidrive's own list",
    ),
}
# The places that take a module of stateset out of the interpreter's table by a
# literal key, with the reason: in the source and the tests that are checked
# above, and in the tests below stateset. What is read there is not followed.
USER_LOADED_MODULES: Sites = {}
BELOW_LOADED_MODULES: Sites = {}
BELOW_STRING_IMPORTS: Sites = {
    (
        "tests/adbguest/test_imports.py",
        "test_every_module_imports_afresh_without_the_programs_above_it",
    ): (
        2,
        "names it expects to be blocked, and adbguest's own",
    ),
    ("tests/adbguest/test_promised_names.py", "_resolve"): (
        1,
        "the names of adbguest's own list",
    ),
    ("tests/adbwire/test_promised_names.py", "_resolve"): (
        1,
        "the names of adbwire's own list",
    ),
}

# Their files that hold the word, with what it is there. None of these is a use.
MENTIONS = {
    "tests/adbguest/test_imports.py": "a name it blocks, and its checker's examples",
    "tests/adbwire/request_checks.py": "comments on a script stateset declares",
    "tests/adbwire/test_pin_floor.py": "comments on a script stateset declares",
    "tests/adbwire/test_read_only_requests.py": "text on a script stateset declares",
}


def lower_tests() -> list[Path]:
    return sorted(path for folder in LOWER_TESTS for path in folder.rglob("*.py"))


def scanned_paths() -> list[Path]:
    """Every source file and test."""
    return [*SRC.rglob("*.py"), *(ROOT / "tests").rglob("*.py")]


def scan(
    *probes: names_reader.File,
) -> tuple[Uses, Counter[tuple[str, str]], frozenset[str], Counter[tuple[str, str]]]:
    """Every source file and test, with `probes`, read once together (a name
    imported across the groups below is then followed): their stateset uses,
    their calls that may import stateset by a string, and the files that import
    the version tests' tables, and the places that take a module of it from the
    interpreter's table. The parsed files are not kept."""
    files = names_reader.files_of(scanned_paths(), *probes)
    return (
        names_reader.read_files(STATESET, files),
        names_reader.string_imports(files, "stateset"),
        frozenset(f.name for f in files if names_reader.takes_version_tables(f)),
        names_reader.loaded_modules(files, "stateset"),
    )


@functools.cache
def scan_of_the_checkout() -> tuple[
    Uses, Counter[tuple[str, str]], frozenset[str], Counter[tuple[str, str]]
]:
    return scan()


def group(probes: tuple[names_reader.File, ...], *, below: bool) -> set[str]:
    """The names of the files below stateset, or of those that use it, with the
    probes that belong there by their folder."""
    folders = tuple(f"{f.relative_to(ROOT).as_posix()}/" for f in LOWER_TESTS)
    paths = lower_tests() if below else users_files()
    found = {path.relative_to(ROOT).as_posix() for path in paths}
    return found | {p.name for p in probes if p.name.startswith(folders) == below}


def users_uses(*probes: names_reader.File) -> Uses:
    uses = scan(*probes)[0] if probes else scan_of_the_checkout()[0]
    return uses.only(group(probes, below=False))


def uses_below(*probes: names_reader.File) -> Uses:
    uses = scan(*probes)[0] if probes else scan_of_the_checkout()[0]
    return uses.only(group(probes, below=True))


def string_imports_in(*, below: bool) -> dict[tuple[str, str], int]:
    files = group((), below=below)
    found = scan_of_the_checkout()[1]
    return {p: n for p, n in found.items() if p[0] in files}


def loaded_modules_in(
    *probes: names_reader.File, below: bool
) -> dict[tuple[str, str], int]:
    files = group(probes, below=below)
    found = (scan(*probes) if probes else scan_of_the_checkout())[3]
    return {p: n for p, n in found.items() if p[0] in files}


def counts(sites: Sites) -> dict[tuple[str, str], int]:
    return {place: count for place, (count, _) in sites.items()}


def imports_stateset(imports: set[str]) -> list[str]:
    """What of `imports` (as `names_reader.imports_of` gives it) is stateset, or
    may be: a string not worked out whose known start may begin it."""
    return [n for n in sorted(imports) if names_reader.may_be_in(n, "stateset")]


def stateset_imports_of(source: str) -> list[str]:
    file = names_reader.File("<test>", "probe", "", ast.parse(source))
    return imports_stateset(names_reader.imports_of([file])["probe", ""])


def test_the_check_sees_each_way_to_import_stateset() -> None:
    for source in (
        "import stateset",
        "from stateset import apps",
        "def test():\n    from stateset import apps\n",
        "import importlib\nimportlib.import_module('stateset.apps')",
        "__import__('stateset')",
        "import importlib\nimportlib.import_module(name)",
        "import importlib\nimportlib.import_module(f'sta{name}')",
    ):
        assert stateset_imports_of(source), source
    for source in (
        "import adbwire",
        "import importlib\nimportlib.import_module('adbwire.cli')",
        "import importlib\nimportlib.import_module(f'adbwire.{name}')",
    ):
        assert stateset_imports_of(source) == [], source
    assert _MENTION.search("monkeypatch.setattr('stateset.apps.x', None)")
    assert not _MENTION.search("adbwire")
    uses = read(
        "def test(monkeypatch):\n    monkeypatch.setattr('stateset.apps.x', 1)\n"
    )
    assert uses.names


def test_no_test_below_stateset_uses_it() -> None:
    # The tests of adbwire and adbguest are left out of the check
    # above, as those packages sit below stateset. That holds only while none of
    # them uses it.
    files = lower_tests()
    assert len(files) > 30
    for folder in LOWER_TESTS:
        assert any(path.is_relative_to(folder) for path in files), folder
    # Every import: at module level, in a function, and by a string.
    imports = names_reader.module_imports(files)
    found = {
        module: imports_stateset(names)
        for (module, _), names in imports.items()
        if imports_stateset(names)
    }
    assert {m: n for m, n in found.items() if n != [names_reader.UNKNOWN]} == {}
    # Each call that may import it by a string, counted by where it is.
    assert string_imports_in(below=True) == counts(BELOW_STRING_IMPORTS)
    # Monkeypatch's dotted strings and attribute reads of a stateset module.
    uses = uses_below()
    assert uses.names == {}
    # The one place left is a path of a module that exists on Windows only
    # (``_winapi``), which cannot be walked elsewhere: no stateset path.
    assert {(file, scope) for file, scope, _ in uses.escapes} <= {
        ("tests/adbwire/test_network_guard.py", "no_real_launch")
    }
    # A second check, independent of the reader: the text itself.
    mentions = {
        path.relative_to(ROOT).as_posix()
        for path in files
        if _MENTION.search(path.read_text(encoding="utf-8"))
    }
    assert mentions == set(MENTIONS)


# Left out of both groups on purpose, with tests/stateset (stateset's own tests): the
# source of stateset itself and of the packages below it (tests/test_layers.py).
SOURCE_LEFT_OUT = ("adbguest", "adbwire", "stateset", "uiprobe")


def test_the_two_groups_and_what_is_left_out_cover_every_file() -> None:
    users, below = group((), below=False), group((), below=True)
    folders = [ROOT / "tests" / "stateset", *(SRC / name for name in SOURCE_LEFT_OUT)]
    left_out = {
        p.relative_to(ROOT).as_posix() for f in folders for p in f.rglob("*.py")
    }
    every = {p.relative_to(ROOT).as_posix() for p in scanned_paths()}
    assert not users & below
    assert not left_out & (users | below)
    assert users | below | left_out == every


def test_the_modules_taken_from_the_table_are_exactly_the_listed_ones() -> None:
    assert loaded_modules_in(below=False) == counts(USER_LOADED_MODULES)
    assert loaded_modules_in(below=True) == counts(BELOW_LOADED_MODULES)


def test_a_module_of_stateset_taken_from_the_table_is_counted() -> None:
    source = """\
import sys
import stateset.cli

def test_loaded_command():
    assert sys.modules["stateset.cli"].PROGRAM == "stateset"
"""
    user = probe("tests/test_zed_loaded.py", source)
    lower = probe("tests/adbwire/probe_loaded.py", source)
    for below, added in ((False, user), (True, lower)):
        found = loaded_modules_in(added, below=below)
        assert found[added.name, "test_loaded_command"] == 1


def test_the_imports_by_a_string_are_exactly_the_listed_ones() -> None:
    assert string_imports_in(below=False) == counts(USER_STRING_IMPORTS)


def string_imports_with(path: str, anchor: str, added: str) -> dict[str, int]:
    """The calls that may import stateset by a string in the file at `path`,
    by scope, with `added` put before `anchor`."""
    source = (ROOT / path).read_text(encoding="utf-8")
    assert source.count(anchor) == 1
    module = path.removesuffix(".py").replace("/", ".")
    file = names_reader.File(
        path,
        module,
        module.rpartition(".")[0],
        ast.parse(source.replace(anchor, added + anchor)),
    )
    found = names_reader.string_imports([file], "stateset")
    return {scope: count for (_, scope), count in found.items()}


def test_one_more_import_by_a_string_in_a_listed_test_is_counted() -> None:
    path = "tests/test_exit_codes.py"
    scope = "test_every_program_reports_a_class_by_the_table"
    found = string_imports_with(
        path,
        '    run = importlib.import_module(f"{program}.cli")._program()\n',
        '    assert importlib.import_module(f"{program}.cli").PROGRAM == program\n',
    )
    assert found[scope] == counts(USER_STRING_IMPORTS)[path, scope] + 1


def test_one_more_blocked_import_below_is_counted() -> None:
    path = "tests/adbguest/test_imports.py"
    scope = "test_every_module_imports_afresh_without_the_programs_above_it"
    found = string_imports_with(
        path,
        "        for name in BLOCKED:\n            monkeypatch.setitem",
        "        for name in BLOCKED:\n"
        "            assert importlib.import_module(name).__name__ == name\n",
    )
    assert found[scope] == counts(BELOW_STRING_IMPORTS)[path, scope] + 1


@pytest.mark.parametrize(
    "body",
    [
        """\
@pytest.mark.parametrize(("zpkg", "zrun"), PROGRAMS.values())
def test_spec(zpkg, zrun):
    assert zpkg.__spec__.name == zpkg.__name__
""",
        """\
for zi, (zname, (zpkg, _)) in enumerate(PROGRAMS.items()):
    assert zpkg.__spec__
""",
        """\
for zpkg, _ in PROGRAMS.values():
    assert attrgetter("__spec__.name")(zpkg)
""",
        # In two pieces: written whole, this file would mention the field.
        'for zpkg, _ in PROGRAMS.values():\n    assert "{0.' + "__spec__"
        '.name}".format(zpkg)\n',
    ],
)
def test_another_attribute_of_the_programs_is_seen(body) -> None:
    assert "stateset.__spec__" in _stateset_of_the_programs(body)
    assert "stateset.__spec__" not in PROMISED


def probe(name: str, source: str) -> names_reader.File:
    module = name.removesuffix(".py").replace("/", ".")
    package = module.rpartition(".")[0]
    return names_reader.File(name, module, package, ast.parse(source))


def test_the_tables_of_the_version_tests_are_imported_only_where_listed() -> None:
    assert scan_of_the_checkout()[2] == set(names_reader.VERSION_TABLE_USERS)
    version = names_reader.files_of([VERSION_TESTS])[0]
    imported = names_reader.imported_test_modules(version)
    assert imported == set(names_reader.VERSION_TEST_IMPORTS)
    for source in (
        "from tests.test_version import PROGRAMS as zed",
        "from .test_version import PACKAGES",
        "from tests import test_version",
        "import tests.test_version",
        "from tests.test_stateset_names_used import PROGRAMS",
    ):
        assert names_reader.takes_version_tables(probe("tests/test_zed.py", source))
    for source in (
        "from tests.family import PROGRAMS",
        "from tests.test_packages import PACKAGES",
    ):
        assert not names_reader.takes_version_tables(probe("tests/test_zed.py", source))
    body = """\
from . import test_version
def test():
    import tests.zed_a, os
    from tests import family
    importlib.import_module("tests.zed_b")
from tests.adbwire import conftest, fake_adb_server, nothing_there
from tests.uidrive import *
"""
    assert names_reader.imported_test_modules(probe("tests/test_zed.py", body)) == {
        "tests.test_version",
        "tests.zed_a",
        "tests.family",
        "tests.zed_b",
        "tests.adbwire.conftest",
        "tests.adbwire.fake_adb_server",
        "tests.adbwire",
        "tests.uidrive",
    }


def test_an_alias_imported_across_the_two_groups_is_followed() -> None:
    lower = probe(
        "tests/adbwire/probe_alias.py",
        "from tests.test_version import stateset_cli as zcli\nassert zcli.PROGRAM\n",
    )
    assert "stateset.cli.PROGRAM" in uses_below(lower).names
    user = probe(
        "tests/test_zed_alias.py",
        "from tests.stateset.test_stateset_cli import cli as zcli\n"
        "assert zcli.PROGRAM\n",
    )
    assert "stateset.cli.PROGRAM" in users_uses(user).names


def test_each_call_that_imports_by_a_string_is_counted_where_it_is() -> None:
    # The helpers of the reader that the checks of stateset and uidrive use.
    file = names_reader.File(
        "<test>",
        "probe",
        "",
        ast.parse("""\
import importlib
import pytest
pytest.importorskip("stateset")
importlib.import_module("adbwire")
def test(name):
    import_module(name), __import__("stateset.apps")
    importlib.import_module(f"adbwire.{name}")
class Test:
    def test(self, name):
        importlib.import_module(f"state{name}")
"""),
    )
    assert names_reader.string_imports([file], "stateset") == {
        ("<test>", "<module>"): 1,
        ("<test>", "test"): 2,
        ("<test>", "Test.test"): 1,
    }


def test_the_names_a_source_mentions() -> None:
    source = """\
a.b.c = 1
getattr(x, "d"), attrgetter("e.f")(x), "stateset.cli"
"not one", "g.", ".h", "i/j.py", b"k", 2
"{0.l.m[n.o].p!r:{q.r}} {s} {0[t]}", "{u.v", "w} {x.y}"
"""
    found = names_reader.mentioned_names(source)
    assert found == {"b", "c", "d", "e", "stateset", "l", "m", "p", "r"}


def test_each_way_to_take_a_module_from_the_table_is_counted_once() -> None:
    def found(body: str) -> int:
        file = probe("tests/test_zed.py", body)
        return sum(names_reader.loaded_modules([file], "stateset").values())

    for body in (
        'sys.modules["stateset"]',
        'runtime.modules["stateset.apps"] = None',
        'del sys.modules["stateset.apps"]',
        'sys.modules.get("stateset")',
        'sys.modules.pop("stateset.apps", None)',
        'sys.modules.setdefault("stateset", module)',
        'sys.modules.__getitem__("stateset")',
        'from sys import modules\nmodules["stateset"]',
        'from sys import modules as loaded\nloaded.get("stateset")',
    ):
        assert found(body) == 1, body
    for body in (
        'sys.modules["uidrive.cli"]',
        'sys.modules["stateset_extra"]',
        'sys.modules.get(f"stateset.{name}")',
        'modules["stateset"]',
        'other["stateset"]',
        '"stateset" in sys.modules',
    ):
        assert found(body) == 0, body
