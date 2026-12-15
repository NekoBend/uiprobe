"""The public names of each package of the distribution, and how they load.

Each package offers the errors its API raises as the very classes of
`uiprobe.errors` and `adbwire.errors`; the lists are written out here. Every
package imports on its own and in any order after the others, in a cold
import. `uicrawl.crawl_run` refuses a read-only `uiprobe.Device` before
anything is written or sent.
"""

from __future__ import annotations

import importlib
import itertools
import sys
from typing import TYPE_CHECKING

import pytest

import adbwire.errors
import uiprobe.errors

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
ERRORS = {
    "uiprobe": READ_ERRORS,
    "stateset": (*READ_ERRORS, "InputFailedError"),
    "uidrive": (*READ_ERRORS, "InputFailedError"),
    "uicrawl": (*READ_ERRORS, "InputFailedError", "NotEmulatorError"),
}


@pytest.mark.parametrize("package", sorted(ERRORS))
def test_each_package_offers_the_errors_of_its_api(package: str) -> None:
    module = importlib.import_module(package)
    offered = sorted(
        name
        for name in module.__all__
        if isinstance(getattr(module, name), type)
        and issubclass(getattr(module, name), uiprobe.errors.UiprobeError)
    )
    assert offered == sorted(ERRORS[package])
    for name in ERRORS[package]:
        home = uiprobe.errors if hasattr(uiprobe.errors, name) else adbwire.errors
        if name == "NotEmulatorError":
            home = importlib.import_module("uicrawl.errors")
        assert getattr(module, name) is getattr(home, name), (package, name)


def test_input_failed_is_one_class_everywhere() -> None:
    stateset = importlib.import_module("stateset")
    uidrive = importlib.import_module("uidrive")
    uicrawl = importlib.import_module("uicrawl")
    assert (
        stateset.InputFailedError
        is uidrive.InputFailedError
        is uicrawl.InputFailedError
        is adbwire.errors.InputFailedError
    )
    assert not hasattr(uiprobe, "InputFailedError")
    assert not hasattr(uiprobe.errors, "InputFailedError")


@pytest.fixture
def unloaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unload every package for the test; the originals come back after it."""
    for name in [n for n in sys.modules if n.split(".")[0] in PACKAGES]:
        monkeypatch.delitem(sys.modules, name)


@pytest.mark.usefixtures("unloaded")
@pytest.mark.parametrize("pair", list(itertools.permutations(PACKAGES, 2)))
def test_every_package_loads_after_any_other(pair: tuple[str, str]) -> None:
    for name in pair:
        importlib.import_module(name)
    for name in pair:
        assert name in sys.modules


@pytest.mark.usefixtures("unloaded")
@pytest.mark.parametrize(
    "order", [PACKAGES, tuple(reversed(PACKAGES)), PACKAGES[3:] + PACKAGES[:3]]
)
def test_all_packages_load_in_several_orders(order: tuple[str, ...]) -> None:
    for name in order:
        importlib.import_module(name)


def test_the_crawl_refuses_a_read_only_device(
    fake_adb: FakeAdbServer, tmp_path: Path
) -> None:
    import uicrawl
    from uicrawl.crawl import Limits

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
