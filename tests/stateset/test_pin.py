"""Tests for launching, stopping and vibrating on a pinned ``Device``.

The device is pinned (``pin=True``) to the transport number the fake adb
server lists. Nothing that changes the device may be written when the pin has
to be proven again or leads to another device, and a launch that was refused
for one of these after it stopped the app says that it stopped it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest

from adbwire.errors import AdbError, InputFailedError
from adbwire.pin import SEND_STOPPED
from adbwire.select import IDENTITY_COMMAND, PIN_NOT_PROVEN
from stateset import Device, vibrate
from tests.adbwire.fake_adb_server import Reset
from tests.fake_device import RESOLVE_INFO, El, FakeAndroid, Screen
from uiprobe.errors import DeviceNotFoundError, LaunchFailedError

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.adbwire.fake_adb_server import FakeAdbServer, Reply

SERIAL = "emulator-5554"
TRANSPORT = 7
RENUMBERED = 8
SHOP = "com.example.shop"

_RESTART = (
    "shell:cmd package resolve-activity ",
    "shell:am force-stop ",
    "shell:cmd package resolve-activity ",
    "shell:am start -W ",
)

SCREENS = (
    Screen("main", f"{SHOP}/.Main", (El((0, 0, 320, 100), text="Shop"),)),
    Screen("alt", f"{SHOP}/.Alt", (El((0, 0, 320, 100), text="Alt"),)),
    Screen("home", "com.example.launcher/.Home", (El((0, 0, 320, 640)),)),
)


class _Clock:
    """A fake clock that only the pause moves."""

    def __init__(self) -> None:
        self.now = 100.0
        self.pauses: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, vibrator=True
    )


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr("adbwire.pin._monotonic", fake.monotonic)
    return fake


@pytest.fixture
def device(android: FakeAndroid, fake_adb: FakeAdbServer, clock: _Clock) -> Device:
    assert android.serial == SERIAL
    pinned = Device(adb_server=fake_adb.address, pin=True)
    pinned._clock = clock.monotonic  # the test seam of Device
    pinned._sleep = clock.sleep
    assert pinned.transport_id == TRANSPORT
    return pinned


def _list_as(fake_adb: FakeAdbServer, number: int) -> None:
    """Make the server list the serial under another transport number."""
    fake_adb.devices[:] = [
        {"serial": SERIAL, "state": "device", "transport_id": number}
    ]


def _changing(fake_adb: FakeAdbServer) -> list[str]:
    return [c for _, _, c in fake_adb.commands if c.startswith("am ")]


def _through(fake_adb: FakeAdbServer, number: int, since: int = 0) -> list[str]:
    """The services asked for right after selecting transport `number`."""
    requests = fake_adb.requests[since:]
    selector = f"host:transport-id:{number}"
    return [
        requests[i + 1]
        for i, request in enumerate(requests[:-1])
        if request == selector
    ]


def _services_after_selection(
    fake_adb: FakeAdbServer, number: int, since: int
) -> list[str]:
    """The `shell:` requests made since `since`, each of which must come
    directly after the selector of transport `number`; no other selector
    (by serial, say) may have been used."""
    requests = fake_adb.requests[since:]
    selectors = [r for r in requests if r.startswith("host:transport")]
    assert set(selectors) == {f"host:transport-id:{number}"}
    services = []
    for i, request in enumerate(requests):
        if request.startswith("shell:"):
            assert requests[i - 1] == f"host:transport-id:{number}"
            services.append(request)
    return services


def _after_read(
    monkeypatch: pytest.MonkeyPatch,
    device: Device,
    number: int,
    action: Callable[[], None],
) -> list[str]:
    """Run `action` right after the `number`-th launcher read; return the
    packages read so far."""
    real = device._launcher_activity
    reads: list[str] = []

    def read(package: str, *, strict: bool) -> str:
        activity = real(package, strict=strict)
        reads.append(package)
        if len(reads) == number:
            action()
        return activity

    monkeypatch.setattr(device, "_launcher_activity", read)
    return reads


def _move_the_pin(fake_adb: FakeAdbServer, device: Device) -> Callable[[], None]:
    """A change that moves `pin_epoch`: the transport is renumbered and a read
    follows it (and proves the device on the new number)."""

    def move() -> None:
        before = device.pin_epoch
        _list_as(fake_adb, RENUMBERED)
        device.foreground()
        assert device.pin_epoch != before

    return move


def _spy_on_start(
    monkeypatch: pytest.MonkeyPatch, device: Device
) -> list[BaseException | None]:
    """Record each call of `_start` and the error it raised, if any."""
    real = device._start
    outcomes: list[BaseException | None] = []

    def start(*args: object, **kwargs: object) -> object:
        try:
            result = real(*args, **kwargs)  # ty: ignore[invalid-argument-type]
        except BaseException as error:
            outcomes.append(error)
            raise
        outcomes.append(None)
        return result

    monkeypatch.setattr(device, "_start", start)
    return outcomes


# --- the pin moves during the launcher read before the start ---


@pytest.mark.parametrize("restart", [False, True])
def test_a_pin_that_moves_during_the_first_read_sends_no_am_command(
    device, android, fake_adb, monkeypatch, restart
):
    reads = _after_read(monkeypatch, device, 1, _move_the_pin(fake_adb, device))
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert "force_stopped" not in info.value.details
    assert reads == [SHOP]
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- the pin moves after the force-stop ---


def test_a_pin_that_moves_during_the_second_read_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    reads = _after_read(monkeypatch, device, 2, _move_the_pin(fake_adb, device))
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert reads == [SHOP, SHOP]
    assert starts == []  # refused after the read, before the start
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


def test_a_transport_renumbered_by_the_stop_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    def stop_then_renumber(command: str) -> bytes:
        answer = android._shell(command)
        _list_as(fake_adb, RENUMBERED)
        return answer

    android.override(re.compile(r"^am force-stop "), stop_then_renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert starts == []
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]
    assert _through(fake_adb, RENUMBERED) == []


def test_a_transport_renumbered_before_the_start_says_force_stopped(
    device, android, fake_adb, monkeypatch
):
    def renumber() -> None:
        _list_as(fake_adb, RENUMBERED)

    reads = _after_read(monkeypatch, device, 2, renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert reads == [SHOP, SHOP]  # both reads were fine; the start was refused
    assert starts == [info.value]  # raised by the start itself
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert "was force-stopped, but the start was not sent" in str(info.value)
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]
    assert _through(fake_adb, RENUMBERED) == []


def test_a_transport_renumbered_before_a_start_without_restart_claims_no_stop(
    device, android, fake_adb, monkeypatch
):
    def renumber() -> None:
        _list_as(fake_adb, RENUMBERED)

    _after_read(monkeypatch, device, 1, renumber)
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP)
    assert len(starts) == 1
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert "force_stopped" not in info.value.details
    assert "force-stopped" not in str(info.value)
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- another device takes the pinned number ---


def _give_away(fake_adb: FakeAdbServer) -> None:
    """Make the server list another serial under the pinned number."""
    fake_adb.devices[:] = [
        {"serial": "emulator-5556", "state": "device", "transport_id": TRANSPORT}
    ]


@pytest.mark.parametrize("moment", ["after the stop", "before the start"])
def test_another_device_behind_the_pin_after_the_stop_says_force_stopped(
    device, android, fake_adb, monkeypatch, moment
):
    if moment == "after the stop":
        real = device._force_stop

        def stop(*args: object) -> None:
            real(*args)
            _give_away(fake_adb)

        monkeypatch.setattr(device, "_force_stop", stop)
    else:
        _after_read(monkeypatch, device, 2, lambda: _give_away(fake_adb))
    starts = _spy_on_start(monkeypatch, device)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True)
    assert info.value.details == {
        "serial": SERIAL,
        "reason": "device_changed",
        "force_stopped": True,
    }
    assert len(starts) == (moment == "before the start")
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


def test_a_device_that_is_not_pinned_and_gone_after_the_stop_says_force_stopped(
    android, fake_adb
):
    device = Device(adb_server=fake_adb.address)

    def stop_then_leave(command: str) -> bytes:
        answer = android._shell(command)
        fake_adb.devices.clear()
        return answer

    android.override(re.compile(r"^am force-stop "), stop_then_leave)
    with pytest.raises(DeviceNotFoundError, match="not found") as info:
        device.launch(SHOP, restart=True)
    assert info.value.details["force_stopped"] is True
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


def test_a_failed_pin_does_not_keep_saying_force_stopped(device, android, fake_adb):
    def stop_then_give_away(command: str) -> bytes:
        answer = android._shell(command)
        _give_away(fake_adb)
        return answer

    android.override(re.compile(r"^am force-stop "), stop_then_give_away)
    with pytest.raises(DeviceNotFoundError) as first:
        device.launch(SHOP, restart=True)
    assert first.value.details["force_stopped"] is True
    with pytest.raises(DeviceNotFoundError) as later:
        device.stop_app(SHOP)
    assert later.value.details == {"serial": SERIAL, "reason": "device_changed"}


@pytest.mark.parametrize("restart", [False, True])
def test_another_device_behind_the_pin_before_any_stop_claims_no_stop(
    device, android, fake_adb, monkeypatch, restart
):
    _after_read(monkeypatch, device, 1, lambda: _give_away(fake_adb))
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart)
    assert info.value.details == {"serial": SERIAL, "reason": "device_changed"}
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- a renumbered transport ---


@pytest.mark.parametrize(
    ("timeout", "in_front"),
    [(10, True), (0, False)],
    ids=["app_in_front", "app_behind_on_the_last_read"],
)
@pytest.mark.parametrize(
    "failure", [Reset(), b"not an identity\n"], ids=["connection", "unreadable"]
)
def test_a_failed_identity_read_after_the_start_ends_the_launch(
    device, android, fake_adb, monkeypatch, failure, timeout, in_front
):
    # The transport is renumbered after the start. The foreground read proves
    # the device again on its second try, but a request has failed by then: the
    # launch neither reports success nor says that another app is in front.
    android.launch_in_front = in_front
    reads: list[str] = []
    real = device._start

    def identity(command: str) -> Reply:
        reads.append(command)
        return failure if len(reads) == 1 else android._shell(command)

    def start(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs)
        _list_as(fake_adb, RENUMBERED)
        android.override(re.compile(re.escape(IDENTITY_COMMAND)), identity)
        return result

    monkeypatch.setattr(device, "_start", start)
    with pytest.raises(AdbError) as info:
        device.launch(SHOP, timeout=timeout)
    assert info.value.details["reason"] == "launch_interrupted"
    assert len(reads) == 2
    assert device.transport_id == RENUMBERED
    assert [c.split()[1] for c in _changing(fake_adb)] == ["start"]


def test_stop_app_writes_nothing_to_a_renumbered_transport(device, android, fake_adb):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.stopped == []


@pytest.mark.parametrize("restart", [False, True])
def test_launch_writes_nothing_to_a_renumbered_transport(
    device, android, fake_adb, restart
):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.stopped == []
    assert _changing(fake_adb) == []


def test_vibrate_writes_nothing_to_a_renumbered_transport(device, android, fake_adb):
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.vibrate(100)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _through(fake_adb, RENUMBERED, since) == []
    assert android.inputs == []


def test_the_calls_go_through_once_a_read_proved_the_new_transport(
    device, android, fake_adb
):
    _list_as(fake_adb, RENUMBERED)
    device.foreground()  # proves the device on the new number
    since = len(fake_adb.requests)
    device.stop_app(SHOP)
    device.vibrate(100)
    assert android.stopped == [SHOP]
    assert [i.kind for i in android.inputs] == ["vibrate"]
    services = _services_after_selection(fake_adb, RENUMBERED, since)
    assert len(services) == 2
    assert services[0].startswith("shell:am force-stop ")
    assert services[1].startswith("shell:nl=$(echo; echo .);")
    assert _through(fake_adb, TRANSPORT, since) == []


# --- the transport of successful calls ---


def test_stop_app_goes_out_on_the_pinned_transport_only(device, android, fake_adb):
    since = len(fake_adb.requests)
    device.stop_app(SHOP)
    assert android.stopped == [SHOP]
    assert _services_after_selection(fake_adb, TRANSPORT, since) == [
        f"shell:am force-stop --user current {SHOP}; echo uiprobe-exit:$?"
    ]


def test_a_restart_goes_out_on_the_pinned_transport_only(device, android, fake_adb):
    since = len(fake_adb.requests)
    device.launch(SHOP, restart=True)
    services = _services_after_selection(fake_adb, TRANSPORT, since)
    sent = [s[: len(p)] for s, p in zip(services, _RESTART, strict=False)]
    assert len(services) >= len(_RESTART)
    assert sent == list(_RESTART)
    assert android.stopped == [SHOP]
    assert device.foreground() == SHOP


def test_vibrate_goes_out_on_the_pinned_transport_only(device, android, fake_adb):
    since = len(fake_adb.requests)
    device.vibrate(100)
    assert [i.kind for i in android.inputs] == ["vibrate"]
    services = _services_after_selection(fake_adb, TRANSPORT, since)
    assert len(services) == 1
    assert services[0].startswith("shell:nl=$(echo; echo .);")


# --- a changing command without a confirmed success ---


def _stop_status_one(android: FakeAndroid, device: Device) -> None:
    android.answer_input(status=1)
    with pytest.raises(LaunchFailedError) as info:
        device.stop_app(SHOP)
    assert info.value.details["reason"] == "stop_failed"
    android.answer_input()


def _start_without_the_success_lines(android: FakeAndroid, device: Device) -> None:
    android.override(re.compile(r"^am start "), b"uiprobe-exit:0\n")
    with pytest.raises(LaunchFailedError) as info:
        device.launch(SHOP)
    assert info.value.details["reason"] == "unexpected_output"


def _vibrate_cut_before_its_marker(android: FakeAndroid, device: Device) -> None:
    android.override(re.compile(r"^nl=\$\(echo; echo \.\);"), b"uiprobe-api:36\n")
    with pytest.raises(InputFailedError) as info:
        device.vibrate(100)
    assert info.value.details["reason"] == "no_exit_status"


def _vibrate_with_a_nonzero_status(android: FakeAndroid, device: Device) -> None:
    android.answer_input(status=1)
    with pytest.raises(InputFailedError) as info:
        device.vibrate(100)
    assert info.value.details["reason"] == "exit_status"
    android.answer_input()


_FAILURES = [
    _stop_status_one,
    _start_without_the_success_lines,
    _vibrate_cut_before_its_marker,
    _vibrate_with_a_nonzero_status,
]


@pytest.mark.parametrize("fail", _FAILURES)
def test_a_stale_proof_is_refused_on_the_same_number_until_a_read(
    device, android, fake_adb, fail
):
    before = device.pin_epoch
    fail(android, device)
    assert device.pin_epoch != before
    stopped = list(android.stopped)
    since = len(fake_adb.requests)
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert android.stopped == stopped
    assert fake_adb.requests[since:] == ["host:devices-l"]  # no service, no selector
    # The read asks the device for its identity again.
    mark = len(fake_adb.commands)
    device.foreground()
    assert IDENTITY_COMMAND in [c for _, _, c in fake_adb.commands[mark:]]
    since = len(fake_adb.requests)
    device.stop_app(SHOP)
    assert android.stopped == [*stopped, SHOP]
    assert _services_after_selection(fake_adb, TRANSPORT, since) == [
        f"shell:am force-stop --user current {SHOP}; echo uiprobe-exit:$?"
    ]


@pytest.mark.parametrize("fail", _FAILURES)
def test_a_stale_proof_is_refused_on_a_renumbered_transport_until_a_read(
    device, android, fake_adb, fail
):
    before = device.pin_epoch
    fail(android, device)
    assert device.pin_epoch != before
    # The server then lists the transport under another number: the next
    # changing command is refused and nothing is written to either number.
    _list_as(fake_adb, RENUMBERED)
    since = len(fake_adb.requests)
    stopped = list(android.stopped)
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert android.stopped == stopped
    assert _through(fake_adb, TRANSPORT, since) == []
    assert _through(fake_adb, RENUMBERED, since) == []
    # A read proves the device on the new number; then the stop works again.
    device.foreground()
    since = len(fake_adb.requests)
    device.stop_app(SHOP)
    assert android.stopped == [*stopped, SHOP]
    assert [s[:20] for s in _through(fake_adb, RENUMBERED, since)] == [
        "shell:am force-stop "
    ]


@pytest.mark.parametrize(
    ("sdk", "ms", "reason"),
    [
        ("", 100, "api_level_unknown"),
        ("25", 100, "unsupported_api_level"),
        ("27", 201, "duration_over_limit"),
    ],
)
def test_a_vibrate_that_ran_no_vibration_keeps_the_proof(
    device, android, sdk, ms, reason
):
    android.props["ro.build.version.sdk"] = sdk
    before = device.pin_epoch
    with pytest.raises(InputFailedError) as info:
        device.vibrate(ms)
    assert info.value.details["reason"] == reason
    assert android.inputs == []
    assert device.pin_epoch == before
    device.stop_app(SHOP)
    assert android.stopped == [SHOP]


def test_a_clean_stop_leaves_the_epoch_alone(device, android):
    before = device.pin_epoch
    device.stop_app(SHOP)
    assert android.stopped == [SHOP]
    assert device.pin_epoch == before


# --- the dispatch arguments of a launch ---

_COMPONENT = f"{SHOP}/.Main"


def _launch_by(device: Device, form: str, **dispatch: object) -> None:
    """One of the three entry points that take `_send_by` and `_epoch`."""
    loose: Any = device
    if form == "component":
        loose._launch_component(SHOP, _COMPONENT, **dispatch)
    else:
        loose.launch(SHOP, restart=form == "restart", **dispatch)


_FORMS = ["plain", "restart", "component"]


@pytest.mark.parametrize("form", _FORMS)
def test_a_stale_epoch_refuses_the_first_changing_command(
    device, android, fake_adb, form
):
    with pytest.raises(DeviceNotFoundError) as info:
        _launch_by(device, form, _epoch=device.pin_epoch - 1)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert "force_stopped" not in info.value.details
    assert _changing(fake_adb) == []
    assert android.stopped == []


@pytest.mark.parametrize("form", _FORMS)
def test_a_send_time_that_has_passed_sends_no_am_command(
    device, android, fake_adb, clock, form
):
    with pytest.raises(DeviceNotFoundError) as info:
        _launch_by(device, form, _send_by=clock.now - 1.0)
    assert info.value.details["reason"] == SEND_STOPPED
    assert info.value.details["why"] == "time_limit"
    assert _changing(fake_adb) == []
    assert android.stopped == []


def test_time_that_passes_after_the_stop_sends_no_start(
    device, android, fake_adb, clock
):
    def stop_then_wait(command: str) -> bytes:
        answer = android._shell(command)
        clock.now += 10.0
        return answer

    android.override(re.compile(r"^am force-stop "), stop_then_wait)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=True, _send_by=clock.now + 5.0)
    assert info.value.details["reason"] == SEND_STOPPED
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


@pytest.mark.parametrize("form", _FORMS)
def test_valid_dispatch_values_let_the_launch_succeed(
    device, android, fake_adb, clock, form
):
    _launch_by(device, form, _send_by=clock.now + 60.0, _epoch=device.pin_epoch)
    assert android.stopped == ([SHOP] if form == "restart" else [])
    assert [c.split()[1] for c in _changing(fake_adb)] == (
        ["force-stop", "start"] if form == "restart" else ["start"]
    )
    assert device.foreground() == SHOP


@pytest.mark.parametrize("form", _FORMS)
def test_a_stale_epoch_wins_over_a_send_time_in_the_future(
    device, fake_adb, clock, form
):
    with pytest.raises(DeviceNotFoundError) as info:
        _launch_by(device, form, _send_by=clock.now + 60.0, _epoch=device.pin_epoch - 1)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _changing(fake_adb) == []


@pytest.mark.parametrize("form", _FORMS)
def test_a_send_time_that_has_passed_wins_over_a_current_epoch(
    device, fake_adb, clock, form
):
    with pytest.raises(DeviceNotFoundError) as info:
        _launch_by(device, form, _send_by=clock.now - 1.0, _epoch=device.pin_epoch)
    assert info.value.details["reason"] == SEND_STOPPED
    assert _changing(fake_adb) == []


@pytest.mark.parametrize("restart", [False, True])
def test_time_that_passes_during_the_first_read_sends_no_am_command(
    device, android, fake_adb, clock, monkeypatch, restart
):
    def pass_the_time() -> None:
        clock.now += 10.0

    _after_read(monkeypatch, device, 1, pass_the_time)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(SHOP, restart=restart, _send_by=clock.now + 5.0)
    assert info.value.details["reason"] == SEND_STOPPED
    assert _changing(fake_adb) == []
    assert android.stopped == []


@pytest.mark.parametrize("moment", ["after the stop", "before the start"])
def test_a_proof_made_again_after_the_stop_refuses_the_approved_epoch_at_the_start(
    device, android, fake_adb, clock, monkeypatch, moment
):
    move = _move_the_pin(fake_adb, device)
    real_stop, real_start = device._force_stop, device._start
    starts: list[int] = []

    def stop(*args: object) -> None:
        real_stop(*args)
        if moment == "after the stop":
            move()

    def start(*args: object, **kwargs: object) -> object:
        starts.append(1)
        if moment == "before the start":
            move()
        return real_start(*args, **kwargs)

    monkeypatch.setattr(device, "_force_stop", stop)
    monkeypatch.setattr(device, "_start", start)
    with pytest.raises(DeviceNotFoundError) as info:
        device.launch(
            SHOP, restart=True, _send_by=clock.now + 60.0, _epoch=device.pin_epoch
        )
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert info.value.details["force_stopped"] is True
    assert starts == [1]
    assert android.stopped == [SHOP]
    assert [c.split()[1] for c in _changing(fake_adb)] == ["force-stop"]


def test_stop_app_refuses_an_epoch_approved_before_a_new_proof(
    device, android, fake_adb, clock
):
    approved = device.pin_epoch
    _move_the_pin(fake_adb, device)()
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP, _send_by=clock.now + 60.0, _epoch=approved)
    assert info.value.details["reason"] == PIN_NOT_PROVEN
    assert _changing(fake_adb) == []
    assert android.stopped == []


def test_stop_app_on_a_pinned_device_refuses_a_send_time_that_has_passed(
    device, android, fake_adb, clock
):
    with pytest.raises(DeviceNotFoundError) as info:
        device.stop_app(SHOP, _send_by=clock.now - 1.0, _epoch=device.pin_epoch)
    assert info.value.details["reason"] == SEND_STOPPED
    assert _changing(fake_adb) == []
    assert android.stopped == []


# --- the exact commands ---

_START = (
    "am start -W --user current -a android.intent.action.MAIN"
    " -c android.intent.category.LAUNCHER -n {}; echo uiprobe-exit:$?"
)
_STOP = f"am force-stop --user current {SHOP}; echo uiprobe-exit:$?"
_RESOLVE = "cmd package resolve-activity"


def test_vibrate_sends_the_typed_out_request(device, fake_adb):
    since = len(fake_adb.requests)
    device.vibrate(100)
    requests = fake_adb.requests[since:]
    assert [r for r in requests if r.startswith("shell:")] == [
        f"shell:{FakeAndroid.vibrate_request(100)}"
    ]


# The start of the vibrate script, typed out. stateset defines it and declares
# it in its vibrate mixin; adbwire's fixed floor does not hold it.
_SCRIPT_START = (
    "nl=$(echo; echo .); nl=${nl%.};"
    ' sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?");'
    ' case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac;'
    ' case "$sdk" in '
)


def test_the_script_start_is_the_typed_out_one():
    assert vibrate._SCRIPT_START == _SCRIPT_START


class _Recording(Device):
    """A stateset Device that records how `_shell_text` calls `_call`."""

    def __init__(self) -> None:
        self.calls: list[tuple[bool, bool]] = []

    def _call(self, send, *, strict, changing, dispatch=None):
        del send, dispatch  # only the flags matter here
        self.calls.append((strict, changing))
        return b""


def test_the_vibrate_script_counts_as_changing_even_when_marked_read_only():
    device = _Recording()
    device._shell_text(_SCRIPT_START + "echo x; esac", read_only=True)
    device._shell_text(vibrate._vibrate_script(100), read_only=True)
    assert device.calls == [(True, True), (True, True)]


def test_a_launch_sends_one_start_of_the_activity_it_read(device, fake_adb):
    device.launch(SHOP)
    assert _changing(fake_adb) == [_START.format("com.example.shop/.Main")]


def test_a_restart_starts_the_activity_of_the_second_read(device, android, fake_adb):
    answers = iter(["com.example.shop/.Main", "com.example.shop/.Alt"])

    def resolve(_command: str) -> bytes:
        return f"{RESOLVE_INFO}{next(answers)}\nuiprobe-exit:0\n".encode()

    android.override(re.compile(r"^cmd package resolve-activity "), resolve)
    device.launch(SHOP, restart=True)
    assert _changing(fake_adb) == [_STOP, _START.format("com.example.shop/.Alt")]


def test_launch_component_starts_the_given_component_and_reads_no_launcher(
    device, fake_adb
):
    since = len(fake_adb.commands)
    loose: Any = device
    loose._launch_component(SHOP, "com.example.shop/.Alt")
    commands = [c for _, _, c in fake_adb.commands[since:]]
    assert _START.format("com.example.shop/.Alt") in commands
    assert [c for c in commands if c.startswith("am ")] == [
        _START.format("com.example.shop/.Alt")
    ]
    assert [c for c in commands if c.startswith(_RESOLVE)] == []
