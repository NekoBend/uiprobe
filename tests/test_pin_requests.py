"""`violations` finds what a pinned device must not be asked."""

from __future__ import annotations

import pytest

from tests.pin_requests import IDENTITY, LISTING, violations

NUMBER = 7
PINNED = f"host:transport-id:{NUMBER}"
READ = "shell:wm size"
PROOF = [LISTING, PINNED, IDENTITY]
ONE_READ = [LISTING, PINNED, READ]


def test_requests_after_a_proof_may_go_out() -> None:
    assert violations([*PROOF, PINNED, READ, *ONE_READ], NUMBER) == []
    assert violations(ONE_READ, NUMBER, proven=True) == []


@pytest.mark.parametrize("service", [READ, "shell:input tap 1 2", "exec:x", "sync:"])
def test_a_service_without_a_proof_is_found(service) -> None:
    [found] = violations([LISTING, PINNED, service, *PROOF], NUMBER)
    assert found == f"#2 {service!r} without a proof"


def test_the_identity_of_another_device_is_no_proof() -> None:
    assert violations([*PROOF, *PROOF], NUMBER, same=False) == []
    [found] = violations([*PROOF, *ONE_READ], NUMBER, same=False)
    assert found == f"#5 {READ!r} without a proof"


@pytest.mark.parametrize("selector", ["host:transport:emulator-5554", f"{PINNED}1"])
@pytest.mark.parametrize("service", [[READ], [IDENTITY], []])
def test_a_selection_of_anything_else_is_found(selector, service) -> None:
    # Also without a service: the server may have refused the selection.
    [found] = violations([LISTING, selector, *service], NUMBER, proven=True)
    assert found == f"#1 {selector!r} is not the pinned number"


@pytest.mark.parametrize("selector", ["host:transport:emulator-5554", f"{PINNED}1"])
def test_an_identity_read_through_anything_else_is_no_proof(selector) -> None:
    found = violations([LISTING, selector, IDENTITY, *ONE_READ], NUMBER)
    assert found == [
        f"#1 {selector!r} is not the pinned number",
        f"#5 {READ!r} without a proof",
    ]


@pytest.mark.parametrize(
    "requests", [[READ], [*ONE_READ, READ], [PINNED, LISTING, READ]]
)
def test_a_service_without_its_own_selection_is_found(requests) -> None:
    [found] = violations(requests, NUMBER, proven=True)
    assert found == f"#{len(requests) - 1} {READ!r} without a selection"


def test_a_proof_that_is_taken_away_does_not_count_for_what_follows() -> None:
    before, after = [*PROOF, *ONE_READ], ONE_READ
    assert violations([*before, *after], NUMBER) == []  # it cannot see that
    assert violations(before, NUMBER) == []
    assert violations(after, NUMBER) == [f"#2 {READ!r} without a proof"]
    assert violations([*PROOF, *after], NUMBER) == []
