"""What the uidrive package offers, and how it loads next to the others.

uidrive offers the errors its API raises as the very classes of
`uiprobe.errors` and `adbwire.errors`; the list is written out here. In a cold
import, uidrive loads before and after each package it is used with.
`cold_modules`, which makes these imports cold, puts `sys.modules` back.
"""

from __future__ import annotations

import importlib
import itertools
import sys

import pytest

import adbwire.errors
import stateset
import uidrive
import uiprobe.errors

from .cold_import import cold_modules

PACKAGES = ("uiprobe", "adbwire", "adbguest", "stateset", "uidrive")

# The errors that uiprobe's API offers, all offered by uidrive too.
READ_ERRORS = (
    "AdbError",
    "AdbServerUnavailableError",
    "DeviceNotFoundError",
    "DeviceOfflineError",
    "DeviceUnauthorizedError",
    "DumpError",
    "ElementNotFoundError",
    "ElementNotVisibleError",
    "LaunchFailedError",
    "MultipleDevicesError",
    "MultipleElementsError",
    "ScreenshotFailedError",
    "UiprobeError",
)


def test_the_package_offers_the_errors_of_its_api() -> None:
    offered = sorted(
        name
        for name in uidrive.__all__
        if isinstance(getattr(uidrive, name), type)
        and issubclass(getattr(uidrive, name), uiprobe.errors.UiprobeError)
    )
    assert offered == sorted((*READ_ERRORS, "InputFailedError"))
    for name in READ_ERRORS:
        assert getattr(uidrive, name) is getattr(uiprobe.errors, name), name
    assert uidrive.InputFailedError is adbwire.errors.InputFailedError
    assert stateset.InputFailedError is uidrive.InputFailedError


@pytest.mark.parametrize(
    "pair",
    [pair for pair in itertools.permutations(PACKAGES, 2) if "uidrive" in pair],
)
def test_the_package_loads_before_and_after_each_other(pair: tuple[str, str]) -> None:
    with cold_modules():
        for name in pair:
            importlib.import_module(name)
        for name in pair:
            assert name in sys.modules


@pytest.mark.parametrize(
    "order", [PACKAGES, tuple(reversed(PACKAGES)), PACKAGES[3:] + PACKAGES[:3]]
)
def test_all_packages_load_in_several_orders(order: tuple[str, ...]) -> None:
    with cold_modules():
        for name in order:
            importlib.import_module(name)


def loaded() -> dict[str, object]:
    """Return the entries of `sys.modules` of the packages."""
    return {n: m for n, m in sys.modules.items() if n.split(".")[0] in PACKAGES}


@pytest.mark.parametrize("fails", [False, True], ids=["returns", "raises"])
def test_cold_modules_puts_the_entries_back(
    *, fails: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = "uidrive._blocked_for_this_test"
    monkeypatch.setitem(sys.modules, blocked, None)
    before = loaded()

    def inside() -> None:
        with cold_modules():
            assert loaded() == {}
            importlib.import_module("uidrive")
            assert sys.modules["uidrive"] is not before["uidrive"]
            sys.modules["uidrive._left_inside"] = None  # ty: ignore[invalid-assignment]
            if fails:
                raise LookupError

    if fails:
        with pytest.raises(LookupError):
            inside()
    else:
        inside()
    # The same names with the very same objects; the None entry is back.
    after = loaded()
    assert after.keys() == before.keys()
    assert all(after[name] is module for name, module in before.items())
    assert after[blocked] is None
