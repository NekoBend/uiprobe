# Copied from NekoBend/adbguest, tests/test_promised_names.py, commit 52dbe9e9b03c69a9ed001f0ffc5286fb782bfff0.
"""The adbguest names that code built on adbguest uses.

The programs import these names from adbguest, or reach them through an
adbguest module (their tests patch some of them). They are listed so that a
change to any of them is seen as a change of what adbguest promises. SOURCE
holds the names the programs' own code uses; TESTS holds the names only their
tests use. This file checks only that each listed name exists. A name may be
listed before anything uses it.
"""

from __future__ import annotations

import importlib

import pytest

# Used by the source of the programs.
SOURCE = (
    "adbguest.clipjar.DEVICE_JAR",
    "adbguest.clipjar.pinned_jar",
    "adbguest.clipjar.require_pinned",
)
# Used only by the programs' tests: values they patch, the module they reach
# into, and the paths that uiprobe's table of moved names looks up
# (tests/test_old_names.py there).
TESTS = (
    "adbguest",
    "adbguest.__file__",
    "adbguest.__name__",
    "adbguest.__version__",
    "adbguest.clipjar",
    "adbguest.clipjar.ACC_PRIVATE",
    "adbguest.clipjar.ACC_PUBLIC",
    "adbguest.clipjar.ACC_STATIC",
    "adbguest.clipjar.AVAILABLE",
    "adbguest.clipjar.BAOS",
    "adbguest.clipjar.BAOS_INIT",
    "adbguest.clipjar.BAOS_TO_STRING",
    "adbguest.clipjar.BAOS_WRITE",
    "adbguest.clipjar.CLASS_NAME",
    "adbguest.clipjar.CLIPDATA",
    "adbguest.clipjar.CLS",
    "adbguest.clipjar.CONCAT",
    "adbguest.clipjar.EQUALS",
    "adbguest.clipjar.EXIT",
    "adbguest.clipjar.FILE",
    "adbguest.clipjar.FILE_DELETE",
    "adbguest.clipjar.FILE_INIT",
    "adbguest.clipjar.FLUSH",
    "adbguest.clipjar.FOR_NAME",
    "adbguest.clipjar.Field",
    "adbguest.clipjar.GET_CAUSE",
    "adbguest.clipjar.GET_CLASS",
    "adbguest.clipjar.GET_METHOD",
    "adbguest.clipjar.GET_METHODS",
    "adbguest.clipjar.INTEGER_TYPE",
    "adbguest.clipjar.INVOKE",
    "adbguest.clipjar.IS",
    "adbguest.clipjar.Insn",
    "adbguest.clipjar.JAR_SHA256",
    "adbguest.clipjar.MAIN",
    "adbguest.clipjar.MAIN_CODE",
    "adbguest.clipjar.METHODS",
    "adbguest.clipjar.METHOD_NAME",
    "adbguest.clipjar.M_REFL",
    "adbguest.clipjar.Meth",
    "adbguest.clipjar.MethodDef",
    "adbguest.clipjar.NEW_PLAIN_TEXT",
    "adbguest.clipjar.NO_INDEX",
    "adbguest.clipjar.NSME",
    "adbguest.clipjar.NSME_INIT",
    "adbguest.clipjar.OBJ",
    "adbguest.clipjar.OPS",
    "adbguest.clipjar.Operand",
    "adbguest.clipjar.PARAM_TYPES",
    "adbguest.clipjar.PRINTLN",
    "adbguest.clipjar.PS",
    "adbguest.clipjar.Pools",
    "adbguest.clipjar.READ",
    "adbguest.clipjar.SELF",
    "adbguest.clipjar.SET",
    "adbguest.clipjar.SET_CODE",
    "adbguest.clipjar.SLEEP",
    "adbguest.clipjar.STR",
    "adbguest.clipjar.SYSTEM_IN",
    "adbguest.clipjar.SYSTEM_OUT",
    "adbguest.clipjar.Str",
    "adbguest.clipjar.Type",
    "adbguest.clipjar.VALUE_OF",
    "adbguest.clipjar.WIDTH",
    "adbguest.clipjar.adler32",
    "adbguest.clipjar.assemble",
    "adbguest.clipjar.build_dex",
    "adbguest.clipjar.build_jar",
    "adbguest.clipjar.code_item",
    "adbguest.clipjar.crc32",
    "adbguest.clipjar.encode",
    "adbguest.clipjar.label_addresses",
    "adbguest.clipjar.le",
    "adbguest.clipjar.mutf8",
    "adbguest.clipjar.put",
    "adbguest.clipjar.shorty",
    "adbguest.clipjar.split_descriptors",
    "adbguest.clipjar.uleb",
    "adbguest.clipjar.words",
)
PROMISED = frozenset({*SOURCE, *TESTS})


def _resolve(name: str) -> object:
    """The object `name` stands for: the longest importable module, then
    attributes."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        try:
            value: object = importlib.import_module(".".join(parts[:end]))
        except ModuleNotFoundError:
            continue
        for attribute in parts[end:]:
            value = getattr(value, attribute)
        return value
    msg = f"no module for {name}"
    raise ModuleNotFoundError(msg)


@pytest.mark.parametrize("name", sorted(PROMISED))
def test_each_promised_name_exists(name: str) -> None:
    assert name.split(".")[0] == "adbguest"
    _resolve(name)


def test_the_lists_are_sorted_and_apart() -> None:
    assert list(SOURCE) == sorted(set(SOURCE))
    assert list(TESTS) == sorted(set(TESTS))
    assert not set(SOURCE) & set(TESTS)
    assert len(SOURCE) > 0
    assert len(TESTS) > 0


def test_a_missing_name_is_seen() -> None:
    with pytest.raises(AttributeError):
        _resolve("adbguest.clipjar.NO_SUCH_NAME")
    with pytest.raises(ModuleNotFoundError):
        _resolve("adbguest_no_such_package.name")
