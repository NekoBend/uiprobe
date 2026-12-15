"""The public names of `uicrawl`.

`uicrawl` offers the errors of its API as the very classes of `uiprobe.errors`
and `adbwire.errors` (and its own `NotEmulatorError`); the list is written out
here. `uicrawl.crawl_run` refuses a read-only `uiprobe.Device` before anything
is written or sent. In a cold import, uicrawl
loads before and after each other package, and all load in several orders.
"""

from __future__ import annotations

import importlib
import itertools
import sys
from typing import TYPE_CHECKING

import pytest

import adbwire.errors
import uicrawl.errors
import uiprobe.errors
from uicrawl.crawl import Limits

from .cold_import import cold_modules

if TYPE_CHECKING:
    from pathlib import Path

    from tests.adbwire.fake_adb_server import FakeAdbServer

PACKAGES = ("uiprobe", "adbwire", "adbguest", "stateset", "uidrive", "uicrawl")

# The errors of uiprobe's API: every device read can raise them.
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
        for name in uicrawl.__all__
        if isinstance(getattr(uicrawl, name), type)
        and issubclass(getattr(uicrawl, name), uiprobe.errors.UiprobeError)
    )
    assert offered == sorted((*READ_ERRORS, "InputFailedError", "NotEmulatorError"))
    for name in READ_ERRORS:
        assert getattr(uicrawl, name) is getattr(uiprobe.errors, name), name
    assert uicrawl.NotEmulatorError is uicrawl.errors.NotEmulatorError


def test_input_failed_is_the_class_of_adbwire() -> None:
    assert uicrawl.InputFailedError is adbwire.errors.InputFailedError


@pytest.mark.parametrize(
    "pair",
    [pair for pair in itertools.permutations(PACKAGES, 2) if "uicrawl" in pair],
)
def test_every_package_loads_after_any_other(pair: tuple[str, str]) -> None:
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


def test_the_crawl_refuses_a_read_only_device(
    fake_adb: FakeAdbServer, tmp_path: Path
) -> None:
    fake_adb.add_device("emulator-5554", transport_id=3)
    device = uiprobe.Device(adb_server=fake_adb.address)
    listed = list(fake_adb.requests)
    out = tmp_path / "run"
    with pytest.raises(TypeError, match=r"^device must be a uicrawl\.Device"):
        uicrawl.crawl_run(
            device,  # ty: ignore[invalid-argument-type]
            "com.example.shop",
            out,
            policy=uicrawl.Policy(),
            limits=Limits(depth=1, actions=1, minutes=1),
        )
    assert fake_adb.requests == listed
    assert not out.exists()
    assert list(tmp_path.iterdir()) == []
