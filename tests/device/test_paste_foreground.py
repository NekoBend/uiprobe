"""``uiprobe type --via clipboard`` without ``--package``: the app in front.

The app in front is read once, before anything is sent (the read the package
check makes with ``--package``), and used as PACKAGE for every later check.
Every device is a strict `FakeAndroid` made with ``clipboard=True,
transport_id=7``, as in ``test_paste.py``.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.device.test_paste import (
    EDIT,
    JAPANESE,
    SERIAL,
    SHOP,
    error_of,
    form,
    query,
    removed,
    run_cli,
    sent_nothing,
    shown,
)
from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device, cli
from uidrive.clipboard import PasteResult
from uiprobe._clishared import EXIT_CODES
from uiprobe.errors import ElementNotFoundError

SYSTEM_UI = "com.android.systemui"


def make(
    fake_adb,
    screens: tuple[Screen, ...] | None = None,
    *,
    serial: str = SERIAL,
    transport_id: int = 7,
    focused_app_line: bool = True,
) -> FakeAndroid:
    return FakeAndroid(
        fake_adb,
        serial,
        screens or form(query(), El((10, 10, 300, 60), text="Title")),
        start="main",
        clipboard=True,
        transport_id=transport_id,
        focused_app_line=focused_app_line,
    )


def front_argv(*extra: str) -> list[str]:
    """``type --via clipboard`` with no ``--package``."""
    return ["type", "--via", "clipboard", *extra, JAPANESE]


def given_argv(*extra: str) -> list[str]:
    return ["type", "--via", "clipboard", "--package", SHOP, *extra, JAPANESE]


IDENTITY = (
    "shell:getprop ro.kernel.qemu; getprop ro.serialno;"
    ' getprop ro.build.fingerprint; echo "$(cat /proc/sys/kernel/random/boot_id'
    ' 2>/dev/null)"'
)


def services(fake_adb, start: int = 0) -> list[str]:
    """The shell, exec and sync requests from `start`, with dump names fixed."""
    return [
        re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", r)
        for r in fake_adb.requests[start:]
        if r.split(":")[0] in {"shell", "exec", "sync"}
    ]


def commands_of(fake_adb, serial: str) -> list[tuple[str, str]]:
    """The commands one device received, in order, with dump names fixed."""
    return [
        (kind, re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", command))
        for who, kind, command in fake_adb.commands
        if who == serial
    ]


def only_read_the_front(fake_adb, android: FakeAndroid, *reads: str) -> None:
    """Fail unless the device got the identity read and exactly `reads` (the
    read of the app in front), and nothing else: no push, helper, dump or input.
    """
    sent_nothing(fake_adb, android)
    assert services(fake_adb) == [IDENTITY, *reads]
    assert android.dumps == 0


# --- the app in front is PACKAGE ---


def test_without_package_the_app_in_front_gets_the_text(fake_adb, capsys):
    android = make(fake_adb)
    code, out, err = run_cli(capsys, fake_adb, *front_argv())
    assert (code, err) == (0, "")
    assert out == (
        "typed 6 characters via clipboard into com.example.shop,"
        " the app in front (checked)\n"
    )
    assert JAPANESE not in out
    assert shown(android) == JAPANESE
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_with_package_the_line_is_unchanged(fake_adb, capsys):
    make(fake_adb)
    code, out, _ = run_cli(capsys, fake_adb, *given_argv())
    assert code == 0
    assert out == "typed 6 characters via clipboard (checked)\n"


def test_the_foreground_route_sends_what_the_package_route_sends(fake_adb):
    # two equivalent fresh devices, the same text; one without a package
    other = "emulator-5556"
    front = make(fake_adb)
    given = make(fake_adb, serial=other, transport_id=9)
    from_front = Device(SERIAL, adb_server=fake_adb.address).paste_text(
        JAPANESE, package=None
    )
    from_given = Device(other, adb_server=fake_adb.address).paste_text(
        JAPANESE, package=SHOP
    )
    assert from_front == from_given == PasteResult(jar_removed=True, package=SHOP)
    # the foreground is read once, the same read the package check makes;
    # nothing is added and nothing is left out: the same commands ...
    assert commands_of(fake_adb, SERIAL) == commands_of(fake_adb, other)
    assert commands_of(fake_adb, SERIAL)
    # ... the same pushed file (bytes, mode, time) ...
    pushes = [
        [(p.path, p.mode, p.data, p.mtime) for p in fake_adb.pushes if p.serial == s]
        for s in (SERIAL, other)
    ]
    assert pushes[0] == pushes[1]
    assert len(pushes[0]) == 1
    assert front.pushed == given.pushed
    # ... and the same clipboard events, helper starts and result
    assert front.clipboard_log == given.clipboard_log == ["set", "paste", "cleared"]
    assert front.helper_starts == given.helper_starts == 1
    assert (front.clipboard, given.clipboard) == ("", "")
    assert shown(front) == shown(given) == JAPANESE
    assert [i.kind for i in front.inputs] == [i.kind for i in given.inputs] == ["key"]


def test_package_is_still_keyword_only_and_required_in_python(fake_adb):
    make(fake_adb)
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(TypeError):
        device.paste_text("x")  # ty: ignore[missing-argument]
    with pytest.raises(TypeError):
        device.paste_text("x", SHOP)  # ty: ignore[missing-argument, too-many-positional-arguments]
    with pytest.raises(TypeError):
        device.paste_text("x", package=5)  # ty: ignore[invalid-argument-type]
    assert fake_adb.requests == ["host:devices-l"]


# --- --json ---


def test_the_json_of_a_success_names_the_package_and_where_it_came_from(
    fake_adb, capsys
):
    make(fake_adb)
    code, out, err = run_cli(capsys, fake_adb, "--json", *front_argv())
    assert (code, err) == (0, "")
    payload = json.loads(out)
    assert list(payload) == [
        "schema",
        "action",
        "length",
        "via",
        "package",
        "package_from",
        "captured_at",
    ]
    assert (payload["package"], payload["package_from"]) == (SHOP, "foreground")
    assert "device" not in payload
    assert SERIAL not in out
    assert JAPANESE not in out


def test_the_json_with_package_says_it_was_given(fake_adb, capsys):
    make(fake_adb)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *given_argv())
    assert code == 0
    payload = json.loads(out)
    assert (payload["package"], payload["package_from"]) == (SHOP, "given")


def refusal(capsys, fake_adb, argv: list[str]) -> dict:
    code, out, err = run_cli(capsys, fake_adb, "--json", *argv)
    assert (code, err) == (12, "")
    error = error_of(out)
    assert error["code"] == "element_not_found"
    assert JAPANESE not in out
    return error


@pytest.mark.parametrize(
    ("argv", "origin"), [(front_argv(), "foreground"), (given_argv(), "given")]
)
def test_a_refusal_names_the_package_and_where_it_came_from(
    fake_adb, capsys, argv, origin
):
    android = make(fake_adb, form(query(focused=False)))
    error = refusal(capsys, fake_adb, argv)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "no_focused_field",
        "package": SHOP,
        "package_from": origin,
    }
    assert error["message"] == (
        "no element has input focus in the dump; nothing was sent"
    )
    sent_nothing(fake_adb, android)


# --- the app changes after the read: refused exactly as with --package ---


@pytest.mark.parametrize(
    ("argv", "origin"), [(front_argv(), "foreground"), (given_argv(), "given")]
)
def test_another_app_in_front_right_after_the_read_is_refused(
    fake_adb, capsys, argv, origin
):
    android = make(fake_adb)
    read = android._dumpsys_window
    calls = []

    def then_other() -> str:
        text = read()
        calls.append(1)
        if len(calls) == 1:  # the read of the app in front
            android.show("other")
        return text

    android._dumpsys_window = then_other
    error = refusal(capsys, fake_adb, argv)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "other_app_in_front",
        "package": SHOP,
        "package_from": origin,
    }
    assert error["message"] == f"{SHOP} is not the app in front; nothing was sent"
    sent_nothing(fake_adb, android)


@pytest.mark.parametrize(
    ("argv", "origin"), [(front_argv(), "foreground"), (given_argv(), "given")]
)
def test_another_app_in_front_during_the_first_dump_is_refused(
    fake_adb, capsys, argv, origin
):
    android = make(fake_adb)
    android.switch_after_dump(1, "other")
    error = refusal(capsys, fake_adb, argv)
    assert error["details"]["reason"] == "other_app_in_front"
    assert error["details"]["package"] == SHOP  # not the app that came later
    assert error["details"]["package_from"] == origin
    sent_nothing(fake_adb, android)


@pytest.mark.parametrize(
    ("argv", "origin"), [(front_argv(), "foreground"), (given_argv(), "given")]
)
def test_another_app_in_front_before_the_key_is_refused(fake_adb, capsys, argv, origin):
    android = make(fake_adb)
    android.switch_after_dump(2, "other")
    error = refusal(capsys, fake_adb, argv)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "other_app_in_front",
        "package": SHOP,
        "package_from": origin,
        "step": "paste",
        "clip_cleared": True,
    }
    assert error["message"] == (
        f"{SHOP} is not the app in front; the paste key was not sent"
    )
    assert not [i for i in android.inputs if i.kind == "key"]
    assert shown(android) == ""
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_a_python_caller_is_refused_the_same_way(fake_adb):
    android = make(fake_adb)
    android.switch_after_dump(1, "other")
    with pytest.raises(ElementNotFoundError) as caught:
        Device(adb_server=fake_adb.address).paste_text("x", package=None)
    assert EXIT_CODES[caught.value.code] == 12
    assert caught.value.details["package"] == SHOP
    assert caught.value.details["package_from"] == "foreground"
    sent_nothing(fake_adb, android)


# --- no app, or no app that can be told, in front: nothing is sent ---


def unknown_front(fake_adb) -> FakeAndroid:
    android = make(fake_adb)
    # a second, different focused app: the source is ambiguous, so unknown
    android.extra_dumpsys["window"] = "  mFocusedApp=ActivityRecord{1 u0 a.b/.C t3}\n"
    return android


def test_an_app_in_front_that_cannot_be_told_sends_nothing(fake_adb, capsys):
    android = unknown_front(fake_adb)
    error = refusal(capsys, fake_adb, front_argv())
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "foreground_unknown",
        "package_from": "foreground",
    }
    assert error["message"] == "the app in front could not be told; nothing was sent"
    assert "a.b" not in json.dumps(error)  # nothing the device printed
    # refused on the one read, before any dump
    only_read_the_front(fake_adb, android, "shell:dumpsys window")


def test_with_package_an_unknown_front_is_still_other_app_in_front(fake_adb, capsys):
    android = unknown_front(fake_adb)
    error = refusal(capsys, fake_adb, given_argv())
    assert error["details"]["reason"] == "other_app_in_front"
    assert error["details"]["package_from"] == "given"
    sent_nothing(fake_adb, android)


def test_no_app_in_front_sends_nothing(fake_adb, capsys):
    # neither source names an app: no mFocusedApp line in the window dump, and
    # the activity dump it falls back to is empty
    android = make(fake_adb, focused_app_line=False)
    android._dumpsys_activities = lambda: ""
    error = refusal(capsys, fake_adb, front_argv())
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "foreground_unknown",
        "package_from": "foreground",
    }
    only_read_the_front(
        fake_adb, android, "shell:dumpsys window", "shell:dumpsys activity activities"
    )


def test_a_front_that_is_not_a_package_name_is_not_used(fake_adb, capsys):
    android = make(
        fake_adb,
        (
            Screen("main", "shop/.Main", (query(),)),
            Screen("other", "com.example.other/.Main", ()),
        ),
    )
    error = refusal(capsys, fake_adb, front_argv())
    assert error == {
        "code": "element_not_found",
        "message": "the app in front could not be told; nothing was sent",
        "details": {
            "command": "type",
            "via": "clipboard",
            "reason": "foreground_unknown",
            "package_from": "foreground",
        },
    }
    assert "package" not in error["details"]
    assert "shop" not in json.dumps(error)
    only_read_the_front(fake_adb, android, "shell:dumpsys window")


def test_the_system_ui_in_front_sends_nothing(fake_adb, capsys):
    shade = El((0, 0, 320, 640), cls=EDIT, focusable=True, focused=True)
    android = make(
        fake_adb,
        (
            Screen("main", f"{SYSTEM_UI}/.Shade", (shade,)),
            Screen("other", "com.example.other/.Main", ()),
        ),
    )
    error = refusal(capsys, fake_adb, front_argv())
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "system_ui_in_front",
        "package": SYSTEM_UI,
        "package_from": "foreground",
    }
    assert error["message"] == (
        "the system UI is in front, not an app; nothing was sent"
    )
    only_read_the_front(fake_adb, android, "shell:dumpsys window")


def test_from_python_an_unknown_front_is_the_same_refusal(fake_adb):
    android = unknown_front(fake_adb)
    with pytest.raises(ElementNotFoundError) as caught:
        Device(adb_server=fake_adb.address).paste_text("x", package=None)
    assert caught.value.details["reason"] == "foreground_unknown"
    assert caught.value.__context__ is None
    only_read_the_front(fake_adb, android, "shell:dumpsys window")


# --- usage and help ---


def test_via_clipboard_without_package_is_no_usage_error(fake_adb, capsys):
    android = make(fake_adb)
    code, out, _ = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "clipboard", "x"
    )
    assert code == 0
    assert "needs --package" not in out
    assert shown(android) == "x"


def test_the_help_says_what_happens_without_package(capsys, fake_adb):
    assert cli.run(["type", "--help"]) == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "--package is required" not in text
    assert (
        "Without --package the app in front is read once, before anything is"
        " sent, and used as PACKAGE; when it cannot be told, or is"
        " com.android.systemui, no helper, clipboard text or input is sent"
        " (exit 12)."
    ) in text
    assert (
        "with --via clipboard: the app that must be in front (default: the app"
        " in front, read before anything is sent)"
    ) in text
    assert fake_adb.requests == []
