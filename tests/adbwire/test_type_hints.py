"""The annotations of adbwire's public API resolve at run time.

For every function and class that a module of adbwire defines under a name
without a leading underscore, and for the classes the tools inherit from:
`typing.get_type_hints` works on it and on each public method and property
(``__init__`` included), so tools that read the annotations keep working.
"""

from __future__ import annotations

import importlib
import inspect
import typing

import pytest

MODULES = ("adb", "errors", "failure", "packagename", "pin", "select", "state")
# Internal, but the tools' Device classes get their methods from them.
BASES = {"_DeviceState", "_PinMixin"}


def public_callables() -> list[tuple[str, object]]:
    found: list[tuple[str, object]] = []
    for short in MODULES:
        module = importlib.import_module(f"adbwire.{short}")
        for name, value in vars(module).items():
            if getattr(value, "__module__", None) != module.__name__:
                continue  # imported from elsewhere
            if name.startswith("_") and name not in BASES:
                continue
            if inspect.isfunction(value):
                found.append((f"{short}.{name}", value))
            elif inspect.isclass(value):
                found.append((f"{short}.{name}", value))
                for attr, member in inspect.getmembers(value):
                    if attr.startswith("_") and attr != "__init__":
                        continue
                    function = member.fget if isinstance(member, property) else member
                    if hasattr(function, "__code__"):
                        found.append((f"{short}.{name}.{attr}", function))
    return found


CALLABLES = public_callables()


def test_the_main_names_are_among_them() -> None:
    assert {
        "adb.AdbClient",
        "adb.AdbClient.__init__",
        "adb.AdbClient.open_exec",
        "adb.AdbClient.push",
        "adb.AdbClient.shell",
        "adb.find_adb",
        "adb.resolve_server_address",
        "errors.AdbwireError",
        "pin._PinMixin.set_pin_watch",
        "select.select_device",
        "state._DeviceState",
    } <= {name for name, _ in CALLABLES}


@pytest.mark.parametrize(("name", "value"), CALLABLES, ids=[n for n, _ in CALLABLES])
def test_the_annotations_resolve(name: str, value: object) -> None:
    assert name
    typing.get_type_hints(value)
