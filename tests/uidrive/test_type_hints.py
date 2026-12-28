"""The annotations of the public API of uidrive resolve at run time.

For every name in `__all__` of uidrive and of its command line package
(`uidrive.cli`: `main` and `run`): `typing.get_type_hints` works on a
function, on a class, and on each public method and property of a class
(``__init__`` included), so tools that read the annotations (documentation
builders, argument checkers) keep working.
"""

from __future__ import annotations

import importlib
import inspect
import typing

import pytest

PACKAGES = ("uidrive", "uidrive.cli")


def public_callables() -> list[tuple[str, object]]:
    found: list[tuple[str, object]] = []
    for package in PACKAGES:
        module = importlib.import_module(package)
        for name in module.__all__:
            value = getattr(module, name)
            if inspect.isclass(value):
                found.append((f"{package}.{name}", value))
                for attr, member in inspect.getmembers(value):
                    if attr.startswith("_") and attr != "__init__":
                        continue
                    function = member.fget if isinstance(member, property) else member
                    if callable(function) and hasattr(function, "__code__"):
                        found.append((f"{package}.{name}.{attr}", function))
            elif callable(value):
                found.append((f"{package}.{name}", value))
    return found


CALLABLES = public_callables()


def test_there_are_many() -> None:
    names = {name for name, _ in CALLABLES}
    assert len(CALLABLES) > 70
    assert {
        "uidrive.Device",
        "uidrive.Device.dump",
        "uidrive.Device.paste_text",
        "uidrive.Device.tap",
        "uidrive.PasteInterrupted.__init__",
        "uidrive.cli.main",
        "uidrive.cli.run",
    } <= names


@pytest.mark.parametrize(("name", "value"), CALLABLES, ids=[n for n, _ in CALLABLES])
def test_the_annotations_resolve(name: str, value: object) -> None:
    assert name
    typing.get_type_hints(value)
