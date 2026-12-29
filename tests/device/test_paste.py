"""Tests for ``Device.paste_text`` and ``uiprobe type --via clipboard``.

Every device is a strict `FakeAndroid` made with ``clipboard=True, transport_id=7``: its
allowlist admits the helper's ``exec:`` command, the ``sync:`` push and the
removal of the jar, and nothing else beyond what a dump and a key need.
"""

from __future__ import annotations

import io
import json
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from adbguest.clipjar import DEVICE_JAR, pinned_jar
from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device, cli
from uiprobe._clishared import EXIT_CODES, _error_object
from uiprobe.errors import UiprobeError

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
FIELD = f"{SHOP}:id/query"
JAPANESE = "日本語テスト"
HELPER = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"
BOOT = "3ea6a12b-8379-445f-852a-73a2c4c3ff17"  # the fake device's boot id
CLEANUP = (
    f'if [ "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)" = {BOOT} ];'
    f" then rm -f {DEVICE_JAR}; echo uiprobe-rm:$?;"
    f" if [ -e {DEVICE_JAR} ]; then echo uiprobe-jar:present;"
    " else echo uiprobe-jar:gone; fi;"
    " left=0; if [ -L /data/local/tmp/oat ]; then left=1;"
    " elif [ -d /data/local/tmp/oat ]; then"
    " if [ ! -r /data/local/tmp/oat ] || [ ! -x /data/local/tmp/oat ]"
    " || ! ls /data/local/tmp/oat >/dev/null 2>&1; then left=1; else"
    " for d in /data/local/tmp/oat/*; do"
    ' if [ -L "$d" ]; then left=1;'
    ' elif [ -d "$d" ]; then'
    ' if [ ! -r "$d" ] || [ ! -x "$d" ] || ! ls "$d" >/dev/null 2>&1;'
    " then left=1; else"
    " for n in odex vdex art; do"
    ' rm -f "$d/uiprobe-clip.$n" || left=1;'
    ' if [ -e "$d/uiprobe-clip.$n" ]; then left=1; fi; done;'
    " fi; fi; done; fi; fi;"
    " if [ $left = 0 ]; then echo uiprobe-oat:gone;"
    " else echo uiprobe-oat:present; fi;"
    " else echo uiprobe-identity:mismatch; fi"
)
JAR_NOTE = f"the helper jar may remain on the device at {DEVICE_JAR}"
CLIP_NOTE = "the text may remain on the device clipboard: copy something else"
EDIT = "android.widget.EditText"


def form(*elements: El) -> tuple[Screen, ...]:
    return (
        Screen("main", f"{SHOP}/.Main", elements),
        Screen("other", "com.example.other/.Main", (El((0, 0, 320, 640)),)),
    )


def query(
    *,
    text: str = "",
    hint: str = "Search",
    cls: str = EDIT,
    focused: bool = True,
    password: bool = False,
) -> El:
    return El(
        (10, 100, 300, 160),
        text=text,
        hint=hint,
        rid=FIELD,
        cls=cls,
        focusable=True,
        focused=focused,
        password=password,
    )


@pytest.fixture
def android(fake_adb) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, form(query(), El((10, 10, 300, 60), text="Title")),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip


@pytest.fixture
def device(android, fake_adb) -> Device:
    assert android.serial == SERIAL
    return Device(adb_server=fake_adb.address)


def run_cli(capsys, fake_adb, *argv: str) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def paste_argv(*extra: str, text: str = JAPANESE, package: str = SHOP) -> list[str]:
    return ["type", "--via", "clipboard", "--package", package, *extra, text]


def shown(android: FakeAndroid) -> str:
    elements = android.screens["main"].elements
    return next((e.text for e in elements if e.cls == EDIT), "")


def sent_nothing(fake_adb, android) -> None:
    assert not [r for r in fake_adb.requests if r == "sync:" or "ClipHelper" in r]
    assert fake_adb.pushes == []
    assert android.helper_starts == 0
    assert android.clipboard is None
    assert not [c for _, _, c in fake_adb.commands if "uiprobe-clip" in c]
    assert android.inputs == []  # no key, tap or text either


def only_listed(fake_adb) -> None:
    """Fail unless the only request was the device list (the object's creation)."""
    assert fake_adb.requests == ["host:devices-l"]


def removed(fake_adb) -> bool:
    """Whether the one command that proves the device and removes the jar went out."""
    return ("shell", CLEANUP) in [(k, c) for _, k, c in fake_adb.commands]


def no_removal(fake_adb) -> bool:
    return not [c for _, _, c in fake_adb.commands if "rm -f" in c and "clip.jar" in c]


def error_of(out: str) -> dict:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]


# --- the happy path ---


def test_the_happy_path_sends_this_sequence(device, android, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    seen = [
        re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", r) for r in fake_adb.requests
    ]
    # the route is pinned: every request selects the transport by its number
    assert seen[0] == "host:devices-l"
    selects = {r for r in seen if r.startswith("host:transport")}
    assert selects == {"host:transport-id:7"}
    services = [r for r in seen if r.split(":")[0] in {"shell", "exec", "sync"}]
    dump = "/data/local/tmp/uiprobe-<id>.xml"
    dumpsys = "shell:dumpsys window"
    windows = [dumpsys, "shell:dumpsys window windows", dumpsys]
    one_dump = [
        f"shell:uiautomator dump {dump}", f"exec:cat {dump}", f"shell:rm -f {dump}"
    ]  # fmt: skip
    looking = [*windows, *one_dump, *windows, dumpsys]  # window, dump, window, activity
    ident = (
        "shell:getprop ro.kernel.qemu; getprop ro.serialno;"
        ' getprop ro.build.fingerprint; echo "$(cat /proc/sys/kernel/random/boot_id'
        ' 2>/dev/null)"'
    )
    assert services == [
        # the pin: the device's identity is read once and kept
        ident,
        # the guard: the app in front, then the window, a dump, the window, the activity
        dumpsys,
        *looking,
        # the device is proven again right before each step that sends
        ident,
        "sync:",  # the helper: push it ...
        f"exec:{HELPER}",  # ... run it
        ident,  # (the text goes on its input, not here)
        # right before the key: the proof FIRST, then the final capture and
        # comparison (window, dump, window, activity), then the key at once
        ident,
        *looking,
        "shell:input keyevent KEYCODE_PASTE; echo uiprobe-exit:$?",
        # one command proves the device (its boot id) and removes the helper's
        # file, whatever happened, and checks that it is gone
        f"shell:{CLEANUP}",
        # the check afterwards: the same reads once more
        *looking,
    ]  # fmt: skip
    assert shown(android) == JAPANESE
    assert android.clipboard == ""
    # the clear byte came after the paste, so the input stayed open until then
    assert android.clipboard_log == ["set", "paste", "cleared"]
    assert android.helper_starts == 1


def test_the_text_is_in_no_request_and_no_file_name(device, android, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    wire = b"".join(fake_adb.wire)
    assert JAPANESE.encode() not in wire
    assert all(JAPANESE not in c for _, _, c in fake_adb.commands)
    (path, mode, data) = android.pushed[0]
    assert (path, mode) == (DEVICE_JAR, 0o100600)
    assert JAPANESE.encode() not in data


def test_the_pushed_file_is_the_pinned_jar_and_it_is_gone_afterwards(
    device, android, fake_adb
):
    device.paste_text(JAPANESE, package=SHOP)
    assert android.pushed == [(DEVICE_JAR, 0o100600, pinned_jar())]
    assert DEVICE_JAR not in android._files
    assert removed(fake_adb)


@pytest.mark.usefixtures("android")
def test_dalvik_cache_is_left_alone(device, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    others = [c for _, _, c in fake_adb.commands if c != CLEANUP]
    assert not [c for c in others if "dalvik" in c or "oat" in c]
    assert "dalvik" not in CLEANUP  # the clean-up never touches that folder


def test_the_cli_prints_a_line_without_the_text(android, fake_adb, capsys):
    code, out, err = run_cli(capsys, fake_adb, *paste_argv())
    assert (code, err) == (0, "")
    assert out == "typed 6 characters via clipboard (checked)\n"
    assert JAPANESE not in out
    assert shown(android) == JAPANESE


@pytest.mark.usefixtures("android")
def test_the_cli_json_names_the_route_and_not_the_text(fake_adb, capsys):
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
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
    assert payload["schema"] == "uiprobe.action/1"
    assert (payload["action"], payload["length"], payload["via"]) == (
        "type",
        6,
        "clipboard",
    )
    assert "device" not in payload  # the route prints no identifier
    assert SERIAL not in out
    assert JAPANESE not in out


@pytest.mark.usefixtures("android")
def test_json_after_the_command_works_too(fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, *paste_argv("--json"))
    assert code == 0
    assert json.loads(out)["via"] == "clipboard"


def test_a_field_with_text_gets_the_text_added(fake_adb):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abc", hint="")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    Device(adb_server=fake_adb.address).paste_text("日本", package=SHOP)
    assert shown(android) == "abc日本"


def test_a_field_whose_text_is_its_hint_is_replaced_by_the_paste(android, fake_adb):
    # The text equals the hint: the placeholder shown as text. After the paste
    # the field shows exactly the pasted text, so the paste replaced it.
    android._screens["main"] = form(query(text="Search"))[0]
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_a_placeholder_followed_by_the_paste_is_not_verified(android, fake_adb, capsys):
    android._screens["main"] = form(query(text="Search"))[0]
    android.paste_transform = lambda _old, clip: "Search" + clip
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "hint_ambiguous")


def test_a_placeholder_replaced_by_another_text_is_not_a_success(
    android, fake_adb, capsys
):
    android._screens["main"] = form(query(text="Search"))[0]
    android.paste_transform = lambda _old, _clip: "something else"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    assert error_of(out)["details"]["reason"] in {"text_differs", "not_verified"}
    assert JAPANESE not in out


def test_a_selected_field_is_not_judged_as_a_replaced_placeholder(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(
            El(
                (10, 100, 300, 160), text="Search", hint="Search", rid=FIELD, cls=EDIT,
                focusable=True, focused=True, selected=True,
            )
        ),
        start="main",
        clipboard=True,
        transport_id=7,
    )  # fmt: skip
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    assert shown(android) == JAPANESE
    assert error_of(out)["details"]["reason"] in {"not_verified", "text_differs"}


def test_an_older_dump_with_a_placeholder_is_replaced_by_the_paste(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="", hint="Search")), start="main",
        api=24, clipboard=True, transport_id=7,
    )  # fmt: skip
    android.hint_as_text = True
    assert b' hint="' not in android.render_xml()
    assert b'text="Search"' in android.render_xml()
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_an_older_dump_with_an_empty_field_is_verified(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="", hint="")), start="main", api=24,
        clipboard=True, transport_id=7,
    )  # fmt: skip
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


# --- type without --via is unchanged ---


def test_type_without_via_sends_the_same_commands_as_before(android, fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, "type", "hello")
    assert (code, out) == (0, "typed 5 characters\n")
    assert [(k, c) for _, k, c in fake_adb.commands] == [
        ("shell", "input text 'hello'; echo uiprobe-exit:$?")
    ]
    assert not [r for r in fake_adb.requests if r == "sync:" or "exec:" in r]
    assert android.helper_starts == 0


@pytest.mark.usefixtures("android")
def test_type_json_without_via_has_no_via_key(fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, "--json", "type", "hi")
    assert code == 0
    assert list(json.loads(out)) == [
        "schema",
        "action",
        "length",
        "device",
        "captured_at",
    ]


@pytest.mark.usefixtures("android")
def test_type_without_via_still_refuses_non_ascii(fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, "--json", "type", JAPANESE)
    assert code == 2
    assert error_of(out)["details"]["character"] == "U+65E5"
    assert fake_adb.requests == []


# --- usage errors, before any contact ---


def test_via_without_a_package_takes_the_app_in_front(android, fake_adb, capsys):
    # no usage error any more: the app in front is read and used as PACKAGE
    code, out, _ = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "clipboard", "x"
    )
    assert code == 0
    payload = json.loads(out)
    assert (payload["package"], payload["package_from"]) == (SHOP, "foreground")
    assert shown(android) == "x"


@pytest.mark.usefixtures("android")
def test_a_package_alone_is_refused(fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, "--json", "type", "--package", SHOP, "x")
    assert code == 2
    assert "only for --via clipboard" in error_of(out)["message"]
    assert fake_adb.requests == []


@pytest.mark.usefixtures("android")
def test_only_the_clipboard_route_exists(fake_adb, capsys):
    code, out, _ = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "intent", "--package", SHOP, "x"
    )
    assert code == 2
    assert fake_adb.requests == []
    assert "intent" not in error_of(out)["message"]  # the arguments are not shown


@pytest.mark.parametrize(
    ("text", "wanted"),
    [
        ("", "empty"),
        ("a" * 1001, "at most 1000"),
        ("a\nb", "newline or tab"),
        ("a\tb", "newline or tab"),
        ("a\x07b", "control"),
        ("a\x7fb", "control"),
        ("a\u2028b", "line-break"),
        ("a\u202eb", "direction"),
        ("a\u200fb", "direction"),
        ("a\u2066b", "direction"),
        ("a\ud800b", "surrogate"),
    ],
)
@pytest.mark.usefixtures("android")
def test_a_text_that_is_not_pasted_is_a_usage_error_before_any_contact(
    fake_adb, capsys, text, wanted
):
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text=text))
    assert code == 2
    assert wanted in error_of(out)["message"]
    assert fake_adb.requests == []


def test_a_text_of_1000_characters_is_taken(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    Device(adb_server=fake_adb.address).paste_text("あ" * 1000, package=SHOP)
    assert shown(android) == "あ" * 1000


def test_emoji_and_joiners_are_taken(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    text = "👍 é 👨‍👩 ️"
    Device(adb_server=fake_adb.address).paste_text(text, package=SHOP)
    assert shown(android) == text


@pytest.mark.parametrize("package", ["", "shop", "com.example.", "com.1x", "a b.c"])
@pytest.mark.usefixtures("android")
def test_a_bad_package_is_refused_before_any_contact(fake_adb, package):
    with pytest.raises(ValueError, match="package"):
        Device(adb_server=fake_adb.address).paste_text("x", package=package)
    assert fake_adb.requests == ["host:devices-l"]


@pytest.mark.usefixtures("android")
def test_wrong_argument_types_are_refused_before_any_contact(fake_adb):
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(TypeError):
        device.paste_text(5, package=SHOP)  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError):
        device.paste_text("x", package=5)  # ty: ignore[invalid-argument-type]
    assert fake_adb.requests == ["host:devices-l"]


# --- refusals: exit 12, nothing sent ---


def refusal(capsys, fake_adb, *, package=SHOP) -> dict:
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv(package=package))
    assert code == 12
    assert err == ""
    error = error_of(out)
    assert error["code"] == "element_not_found"
    assert JAPANESE not in out
    return error


def test_refused_when_another_app_is_in_front(android, fake_adb, capsys):
    error = refusal(capsys, fake_adb, package="com.example.other")
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "other_app_in_front",
        "package": "com.example.other",
        "package_from": "given",
    }
    assert (
        error["message"]
        == "com.example.other is not the app in front; nothing was sent"
    )
    sent_nothing(fake_adb, android)


def test_refused_when_the_app_in_front_cannot_be_told(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.extra_dumpsys["window"] = "  mFocusedApp=ActivityRecord{1 u0 a.b/.C t3}\n"
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    sent_nothing(fake_adb, android)


def test_refused_when_no_element_has_focus(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(focused=False)),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "no_focused_field"
    assert (
        error["message"] == "no element has input focus in the dump; nothing was sent"
    )
    sent_nothing(fake_adb, android)


def test_refused_when_the_focused_element_is_not_an_edit_text(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(cls="android.widget.AutoCompleteTextView")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "no_focused_field"
    assert error["details"]["not_edit_text"] is True
    assert "AutoComplete" not in json.dumps(error)  # device names are not shown
    sent_nothing(fake_adb, android)


def test_refused_when_several_elements_have_focus(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(), El((10, 200, 300, 260), cls=EDIT, focused=True, rid="b:id/two")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "several_focused_fields"
    assert error["details"]["count"] == 2
    sent_nothing(fake_adb, android)


def test_refused_for_a_password_field(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(password=True)),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "password_field"
    assert error["message"] == "the focused field is a password field; nothing was sent"
    sent_nothing(fake_adb, android)


def test_a_screen_of_another_app_covering_the_form_is_refused(
    android, fake_adb, capsys
):
    android.show("other")
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    assert "foreground" not in error["details"]
    sent_nothing(fake_adb, android)


def test_a_refusal_from_python_is_the_same_error(device, android, fake_adb):
    from uiprobe.errors import ElementNotFoundError

    android.show("other")
    with pytest.raises(ElementNotFoundError) as caught:
        device.paste_text("x", package=SHOP)
    assert EXIT_CODES[caught.value.code] == 12
    sent_nothing(fake_adb, android)


# --- after the paste: exit 14 ---


def failure(capsys, fake_adb, text: str = JAPANESE) -> dict:
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv(text=text))
    assert code == 14
    assert err == ""
    error = error_of(out)
    assert error["code"] == "input_failed"
    assert text not in out
    return error


def test_a_cut_text_is_text_cut_with_both_lengths(android, fake_adb, capsys):
    android.paste_limit = 3
    error = failure(capsys, fake_adb)
    assert error == {
        "code": "input_failed",
        "message": "pasted text was cut by the field: 3 of 6 characters shown; the"
        " field may have a length limit; do not simply run it again",
        "details": {
            "command": "type",
            "via": "clipboard",
            "step": "verify",
            "reason": "text_cut",
            "sent_length": 6,
            "shown_length": 3,
            "clip_cleared": True,
        },
    }
    assert shown(android) == "日本語"
    assert android.clipboard == ""  # cleared all the same
    assert removed(fake_adb)


def test_a_cut_text_after_the_earlier_text(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abc", hint="")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_limit = 5
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "text_cut"
    assert (error["details"]["sent_length"], error["details"]["shown_length"]) == (6, 2)


def test_nothing_arriving_is_text_differs_not_text_cut(android, fake_adb, capsys):
    android.paste_limit = 0
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "text_differs"


def test_another_text_is_text_differs(android, fake_adb, capsys):
    android.paste_transform = lambda old, clip: old + clip[::-1]
    error = failure(capsys, fake_adb)
    assert error == {
        "code": "input_failed",
        "message": "the field does not show the pasted text",
        "details": {
            "command": "type",
            "via": "clipboard",
            "step": "verify",
            "reason": "text_differs",
            "sent_length": 6,
            "length_before": 0,
            "length_after": 6,
            "clip_cleared": True,
        },
    }
    assert "".join(reversed(JAPANESE)) not in json.dumps(error, ensure_ascii=False)


def test_a_longer_text_than_sent_is_text_differs(android, fake_adb, capsys):
    android.paste_transform = lambda old, clip: old + clip + "!"
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"


def test_the_earlier_text_changed_is_text_differs(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abc", hint="")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_transform = lambda _old, clip: "xyz" + clip
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"
    assert shown(android) == "xyz" + JAPANESE


def test_a_paste_that_did_nothing_is_text_differs(android, fake_adb, capsys):
    android.paste_transform = lambda old, _clip: old
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"


def test_a_field_that_lost_focus_is_not_verified(android, fake_adb, capsys):
    android.paste_drops_focus = True
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "verify",
        "reason": "not_verified",
        "why": "field_changed",
        "sent_length": 6,
        "length_before": 0,
        "clip_cleared": True,
    }


def test_the_text_inserted_in_the_middle_is_accepted(fake_adb):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abcd", hint="")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_transform = lambda old, clip: old[:2] + clip + old[2:]
    Device(adb_server=fake_adb.address).paste_text("日本", package=SHOP)
    assert shown(android) == "ab日本cd"


def test_a_cut_text_in_python_is_an_input_failed_error(device, android):
    android.paste_limit = 2
    from adbwire.errors import InputFailedError

    with pytest.raises(InputFailedError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert EXIT_CODES[caught.value.code] == 14
    assert caught.value.details["shown_length"] == 2


# --- the clean-up, in every failure path ---


@pytest.mark.usefixtures("android")
def test_the_hash_check_refuses_other_bytes_before_anything_is_sent(
    fake_adb, capsys, monkeypatch
):
    from adbguest import clipjar

    monkeypatch.setattr(clipjar, "build_jar", lambda: b"not the helper")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    details = error_of(out)["details"]
    assert (details["step"], details["reason"]) == ("build", "helper_not_pinned")
    assert fake_adb.requests == ["host:devices-l"]


def test_other_bytes_cannot_go_through_the_paste_route_to_the_push(
    device, android, fake_adb, monkeypatch
):
    from uidrive import clipboard

    monkeypatch.setattr(
        clipboard._ClipboardMixin, "_helper_jar", staticmethod(lambda: b"evil")
    )
    with pytest.raises(ValueError, match="not the pinned one"):
        device.paste_text(JAPANESE, package=SHOP)
    assert fake_adb.pushes == []
    assert android.helper_starts == 0


def test_a_refused_push_is_an_adb_error_without_the_devices_words(
    android, fake_adb, capsys
):
    fake_adb.fail_pushes("couldn't create file: Read-only file system")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    error = error_of(out)
    assert error["message"] == "the adb request failed"
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "push",
    }
    assert "Read-only" not in out
    assert removed(fake_adb)
    assert android.helper_starts == 0
    assert android.clipboard is None


@pytest.mark.usefixtures("android")
def test_an_adb_failure_to_start_the_push_still_removes_the_jar(fake_adb, capsys):
    fake_adb.fail_request("sync:", "no sync here")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    assert error_of(out)["details"]["step"] == "push"
    assert "no sync here" not in out
    assert removed(fake_adb)


def test_a_helper_that_reports_an_error_before_ok(android, fake_adb, capsys):
    android.helper_fault = "error_at_start"
    error = failure(capsys, fake_adb)
    # the text was sent: the helper's word that it failed is not a clear
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "set_clip",
        "reason": "helper_error",
        "helper_error": "java.lang.NoSuchMethodException",
        "clip_may_hold_text": True,
    }
    assert error["message"].endswith(CLIP_NOTE)
    assert android.clipboard is None  # never set, but uiprobe cannot know
    assert removed(fake_adb)
    assert shown(android) == ""


def test_an_error_class_outside_the_known_set_is_shown_as_other(
    android, fake_adb, capsys
):
    android.helper_fault = "error_unknown_class"
    error = failure(capsys, fake_adb)
    assert error["details"]["helper_error"] == "other"
    assert "Weird" not in json.dumps(error)


def test_a_helper_that_cannot_start_leaves_no_answer(android, fake_adb, capsys):
    android.helper_fault = "no_file"
    error = failure(capsys, fake_adb)
    assert error["details"]["step"] == "set_clip"
    assert error["details"]["reason"] == "no_answer"
    assert error["details"]["clip_may_hold_text"] is True
    assert removed(fake_adb)
    assert "ClassNotFound" not in json.dumps(error)  # device output is never shown


def test_a_silent_helper_times_out_and_is_told_to_clear(
    android, fake_adb, capsys, monkeypatch
):
    from stateset import clipboard

    monkeypatch.setattr(clipboard, "HELPER_START_TIMEOUT", 0.3)
    android.helper_fault = "silent"
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "helper_timeout"
    assert error["details"]["clip_may_hold_text"] is True
    assert removed(fake_adb)
    assert android.inputs == []  # no paste key


def test_lines_that_are_not_the_helpers_words_are_ignored(android, fake_adb, capsys):
    android.helper_fault = "noisy"
    code, out, _ = run_cli(capsys, fake_adb, *paste_argv())
    assert code == 0
    assert shown(android) == JAPANESE
    assert "linker" not in out


def test_a_failing_paste_key_clears_removes_and_shows_nothing_of_the_device(
    device, android, fake_adb, capsys
):
    android.answer_input(status=1, output="SECRET-DEVICE-WORDS\n")
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "exit_status",
        "clip_cleared": True,
    }
    assert "SECRET" not in json.dumps(error)
    assert android.clipboard == ""
    assert android.clipboard_log == ["set", "paste", "cleared"]
    assert removed(fake_adb)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.__context__ is None  # nothing the device printed is kept
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("answer", [b"uiprobe-exit:0", b"uiprobe-exit:0\r"])
def test_the_paste_key_refuses_a_cut_marker_line(android, fake_adb, capsys, answer):
    # Success before: a marker line cut before its line feed was read as
    # complete.
    android.override(re.compile(r"^input keyevent KEYCODE_PASTE"), answer)
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "no_exit_status",
        "clip_cleared": True,
    }
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_a_helper_that_fails_to_clear_leaves_the_text_and_says_so(
    android, fake_adb, capsys
):
    android.helper_fault = "error_at_clear"
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "clear",
        "reason": "helper_error",
        "helper_error": "java.lang.SecurityException",
        "clip_may_hold_text": True,
    }
    assert error["message"].endswith(CLIP_NOTE)
    assert android.clipboard == JAPANESE  # the fake could not clear it either
    assert removed(fake_adb)


def test_a_failed_dump_afterwards_is_a_dump_error_in_fixed_words(
    android, fake_adb, capsys
):
    android.fail_dump(3)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 11
    error = error_of(out)
    assert error["code"] == "dump_failed"
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "dump_failed",
        "step": "verify",
        "clip_cleared": True,
    }
    assert "idle state" not in out  # what the device printed is not shown
    assert android.clipboard == ""
    assert removed(fake_adb)
    assert shown(android) == JAPANESE  # the paste itself worked


def test_ctrl_c_clears_the_clipboard_and_removes_the_jar(
    android, fake_adb, capsys, monkeypatch
):
    interrupt_first_read(monkeypatch)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 130
    assert json.loads(out)["error"]["code"] == "interrupted"
    assert android.clipboard == ""  # the helper was told to clear
    assert android.clipboard_log == ["set", "cleared"]
    assert removed(fake_adb)
    assert JAPANESE not in out


def test_ctrl_c_from_python_reaches_the_caller_after_the_clean_up(
    device, android, fake_adb, monkeypatch
):
    interrupt_first_read(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        device.paste_text(JAPANESE, package=SHOP)
    assert android.clipboard == ""
    assert removed(fake_adb)


def interrupt_first_read(monkeypatch, *, then=None) -> None:
    """Make the first read of the helper's output raise `KeyboardInterrupt`."""
    from adbwire.adb import ExecStream

    real = ExecStream.read_line
    calls = []

    def read_line(self, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            if then is not None:
                then()
            raise KeyboardInterrupt
        return real(self, timeout)

    monkeypatch.setattr(ExecStream, "read_line", read_line)


# --- the removal goes through the pin, and its result is checked ---


def pinned(fake_adb) -> tuple[FakeAndroid, Device]:
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    return android, Device(adb_server=fake_adb.address, pin=True)


def test_the_removal_uses_the_pinned_transport(fake_adb):
    _android, device = pinned(fake_adb)
    result = device.paste_text(JAPANESE, package=SHOP)
    assert result.jar_removed is True
    assert removed(fake_adb)
    rm = fake_adb.requests.index(f"shell:{CLEANUP}")
    assert fake_adb.requests[rm - 1] == "host:transport-id:7"


def test_a_failed_pin_sends_no_removal_and_says_the_jar_may_remain(
    fake_adb, monkeypatch
):
    _android, device = pinned(fake_adb)

    def lose_the_pin() -> None:
        device._broken = ("the device changed", {"serial": SERIAL})

    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    def read_line(_self, _timeout=None):
        lose_the_pin()
        raise AdbError("the stream broke", details={"request": "x"})

    monkeypatch.setattr(ExecStream, "read_line", read_line)
    with pytest.raises(AdbError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert no_removal(fake_adb)
    assert caught.value.details["jar_may_remain"] is True
    assert caught.value.message.endswith(JAR_NOTE)


def test_ctrl_c_with_a_failed_pin_sends_no_removal(fake_adb, monkeypatch):
    android, device = pinned(fake_adb)

    def lose_the_pin() -> None:
        device._broken = ("the device changed", {"serial": SERIAL})

    interrupt_first_read(monkeypatch, then=lose_the_pin)
    with pytest.raises(KeyboardInterrupt):
        device.paste_text(JAPANESE, package=SHOP)
    assert no_removal(fake_adb)
    assert android.clipboard == ""  # the helper was still told to clear


def test_a_denied_unlink_is_a_warning_when_the_paste_worked(android, fake_adb, capsys):
    android.jar_rm_denied = android.helper_keeps_jar = True
    code, out, err = run_cli(capsys, fake_adb, *paste_argv())
    assert code == 0  # the text is in the field: a second run would paste again
    assert out == "typed 6 characters via clipboard (checked)\n"
    assert err == f"uidrive: warning: {JAR_NOTE}\n"
    assert shown(android) == JAPANESE
    assert DEVICE_JAR in android._files


def test_a_denied_unlink_is_in_the_json_of_a_success(android, fake_adb, capsys):
    android.jar_rm_denied = android.helper_keeps_jar = True
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0
    assert json.loads(out)["warnings"] == [JAR_NOTE]


def test_a_denied_unlink_from_python(device, android):
    android.jar_rm_denied = android.helper_keeps_jar = True
    assert device.paste_text(JAPANESE, package=SHOP).jar_removed is False


def test_a_denied_unlink_is_added_to_an_error_after_the_paste(
    android, fake_adb, capsys
):
    android.jar_rm_denied = android.helper_keeps_jar = True
    android.paste_limit = 3
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "text_cut"  # the paste's own verdict stands
    assert error["details"]["jar_may_remain"] is True
    assert error["message"].endswith(JAR_NOTE)


def test_a_denied_unlink_is_added_to_an_error_before_the_paste(
    android, fake_adb, capsys
):
    android.jar_rm_denied = android.helper_keeps_jar = True
    android.helper_fault = "error_at_start"
    error = failure(capsys, fake_adb)
    assert error["details"]["jar_may_remain"] is True
    assert error["message"].endswith(JAR_NOTE)


# --- right before the key: the same field in the same app ---


def moved_screens(*extra: El) -> tuple[Screen, ...]:
    return (
        *form(query(), El((10, 10, 300, 60), text="Title")),
        Screen("changed", f"{SHOP}/.Main", extra),
    )


def late_refusal(capsys, fake_adb, android, reason: str, *, text: str = "") -> dict:
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 12
    error = error_of(out)
    assert error["code"] == "element_not_found"
    assert error["details"]["reason"] == reason
    assert error["details"]["step"] == "paste"
    assert error["details"]["clip_cleared"] is True  # only what was confirmed
    assert isinstance(error["message"], str)
    assert "the paste key was not sent" in error["message"]
    assert not [i for i in android.inputs if i.kind == "key"]  # never pressed
    assert shown(android) == text
    assert android.clipboard == ""
    assert removed(fake_adb)
    assert JAPANESE not in out
    return error


def test_the_field_moved_before_the_key(fake_adb, capsys):
    moved = El((10, 300, 300, 360), hint="Search", rid=FIELD, cls=EDIT, focused=True)
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        moved_screens(moved),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.switch_after_dump(1, "changed")
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_another_field_took_the_focus_before_the_key(fake_adb, capsys):
    other = El(
        (10, 100, 300, 160), hint="Name", rid=f"{SHOP}:id/name", cls=EDIT, focused=True
    )
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        moved_screens(other),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.switch_after_dump(1, "changed")
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_the_focus_left_every_field_before_the_key(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, moved_screens(El((10, 10, 100, 40), text="x")),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip
    android.switch_after_dump(1, "changed")
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_the_field_became_a_password_field_before_the_key(fake_adb, capsys):
    secret = El(
        (10, 100, 300, 160),
        hint="Search",
        rid=FIELD,
        cls=EDIT,
        focused=True,
        password=True,
    )
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        moved_screens(secret),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.switch_after_dump(1, "changed")
    late_refusal(capsys, fake_adb, android, "password_field")


def test_another_window_has_the_focus_from_the_start(android, fake_adb, capsys):
    # the app in front is the form's own, but the window that has input focus
    # belongs to an overlay of another app: refused before anything is sent
    android.focus_window = ("Overlay", "com.example.overlay")
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    sent_nothing(fake_adb, android)


def test_an_overlay_takes_the_focus_before_the_key(android, fake_adb, capsys):
    def overlay() -> None:
        android.focus_window = ("Overlay", "com.example.overlay")

    android.dump_hooks[2] = overlay  # right after the dump before the key
    late_refusal(capsys, fake_adb, android, "other_app_in_front")


def test_another_app_came_to_the_front_before_the_key(android, fake_adb, capsys):
    android.switch_after_dump(2, "other")
    late_refusal(capsys, fake_adb, android, "other_app_in_front")


def test_another_app_came_to_the_front_during_the_first_dump(android, fake_adb, capsys):
    android.switch_after_dump(1, "other")
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    sent_nothing(fake_adb, android)


@pytest.mark.parametrize("rid", [FIELD, ""])
def test_another_activity_with_the_same_field_is_refused(fake_adb, capsys, rid):
    # the same class, id (also empty), package and bounds, in another activity
    same = El((10, 100, 300, 160), hint="Search", rid=rid, cls=EDIT, focused=True)
    first = El((10, 100, 300, 160), hint="Search", rid=rid, cls=EDIT, focused=True)
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (
            Screen("main", f"{SHOP}/.Main", (first,)),
            Screen("again", f"{SHOP}/.Other", (same,)),
        ),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.helper_hook = lambda: android.show("again")
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_the_same_field_under_another_parent_is_refused(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    # the same field, but now inside a list (the fake nests what follows a
    # scrollable element), which changes the chain above it
    nested = (
        El(
            (0, 0, 320, 640),
            cls="androidx.recyclerview.widget.RecyclerView",
            scrollable=True,
        ),
        query(),
    )
    android._screens["again"] = Screen("again", f"{SHOP}/.Main", nested)
    android.helper_hook = lambda: android.show("again")
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_a_failed_recheck_dump_clears_and_removes(android, fake_adb, capsys):
    android.fail_dump(2)
    code, _out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 11
    assert not [i for i in android.inputs if i.kind == "key"]
    assert android.clipboard == ""
    assert removed(fake_adb)


# --- after the key: the same field again, or not verified ---


def swapped(fake_adb, *, rid: str, bounds=(10, 300, 300, 360), first_rid=None):
    first = (
        query()
        if first_rid is None
        else El(
            (10, 100, 300, 160), hint="Search", rid=first_rid, cls=EDIT, focused=True
        )
    )
    other = El(bounds, hint="Search", rid=rid, cls=EDIT, focused=True)
    android = FakeAndroid(
        fake_adb, SERIAL, (*form(first), Screen("swapped", f"{SHOP}/.Main", (other,))),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_then_show = "swapped"
    return android


def test_a_replacement_field_with_the_same_id_does_not_pass(fake_adb, capsys):
    swapped(fake_adb, rid=FIELD)
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "not_verified"
    assert error["details"]["why"] == "field_changed"


def test_a_replacement_field_with_no_id_does_not_pass(fake_adb, capsys):
    swapped(fake_adb, rid="", first_rid="")
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "not_verified"
    assert error["details"]["why"] == "field_changed"


def test_a_selection_replaced_by_the_paste_is_not_verified(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abcd", hint="")),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_transform = lambda old, clip: old[:1] + clip + old[3:]
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "not_verified"
    assert error["details"]["why"] == "selection_replaced"


def test_a_field_that_normalises_the_text_is_not_verified(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.paste_transform = lambda old, _clip: old + "e\u0301"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="é"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


def older_dump(fake_adb, text: str) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, form(query(text=text, hint="")), start="main", api=24,
        clipboard=True, transport_id=7,
    )  # fmt: skip


def test_text_already_in_a_field_of_an_older_dump_makes_a_paste_not_verified(
    fake_adb, capsys
):
    # no hint attribute: "AB" may be a hint or typed text. A paste that left
    # "AB" for the text "AB" is neither a success nor a failure to guess at.
    android = older_dump(fake_adb, "AB")
    android.paste_transform = lambda old, _clip: old
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="AB"))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "not_verified"
    assert error_of(out)["details"]["why"] == "hint_ambiguous"


def test_the_same_dump_does_not_make_a_cut_of_abc_certain(fake_adb, capsys):
    android = older_dump(fake_adb, "AB")
    android.paste_transform = lambda old, _clip: old
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="ABC"))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "not_verified"


# --- the time limits ---


def test_a_key_that_would_come_too_late_is_not_sent(
    android, fake_adb, capsys, monkeypatch
):
    from uidrive import clipboard

    monkeypatch.setattr(clipboard, "PASTE_WINDOW", 0.5)
    error = failure(capsys, fake_adb)
    assert error["details"]["step"] == "paste"
    assert error["details"]["reason"] == "deadline"
    assert error["details"]["clip_cleared"] is True
    assert not [i for i in android.inputs if i.kind == "key"]
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_the_route_has_a_total_time_limit(android, fake_adb, capsys, monkeypatch):
    from uidrive import clipboard

    monkeypatch.setattr(clipboard, "ROUTE_LIMIT", -1.0)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    assert error_of(out)["details"]["reason"] == "deadline"
    sent_nothing(fake_adb, android)  # even the guard is inside the limit


def test_the_paste_window_is_shorter_than_the_helpers_own_timer():
    from uidrive import clipboard

    assert clipboard.PASTE_WINDOW < 15  # the pinned helper clears after 15 s
    assert clipboard.ROUTE_LIMIT > clipboard.PASTE_WINDOW


# --- text on standard input ---


def stdin_text(monkeypatch, data: bytes) -> None:
    monkeypatch.setattr(
        sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
    )


STDIN_ARGV = ["type", "--via", "clipboard", "--package", SHOP, "--text-stdin"]


@pytest.mark.parametrize("ending", [b"", b"\n", b"\r\n"])
def test_text_from_standard_input_is_pasted(
    android, fake_adb, capsys, monkeypatch, ending
):
    stdin_text(monkeypatch, JAPANESE.encode() + ending)
    code, out, _ = run_cli(capsys, fake_adb, *STDIN_ARGV)
    assert code == 0
    assert out == "typed 6 characters via clipboard (checked)\n"
    assert shown(android) == JAPANESE


@pytest.mark.usefixtures("android")
def test_only_one_final_newline_is_dropped(fake_adb, capsys, monkeypatch):
    stdin_text(monkeypatch, b"abc\n\n")
    code, _out, _ = run_cli(capsys, fake_adb, "--json", *STDIN_ARGV)
    assert code == 2  # the second newline is a character that is not pasted
    assert fake_adb.requests == []


@pytest.mark.parametrize(
    ("argv", "data", "wanted"),
    [
        (STDIN_ARGV, b"\xff\xfe", "not valid UTF-8"),
        (STDIN_ARGV, b"", "empty"),
        (STDIN_ARGV, b"\n", "empty"),
        (STDIN_ARGV, b"a" * 5000, "more than 1000"),
        ([*STDIN_ARGV, "text"], b"x", "not both"),
        (["type", "--text-stdin"], b"x", "only for --via clipboard"),
        (["type", "--via", "clipboard", "--package", SHOP], b"x", "TEXT is missing"),
    ],
)
@pytest.mark.usefixtures("android")
def test_bad_standard_input_is_a_usage_error_before_any_contact(
    fake_adb, capsys, monkeypatch, argv, data, wanted
):
    stdin_text(monkeypatch, data)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *argv)
    assert code == 2
    assert wanted in error_of(out)["message"]
    assert fake_adb.requests == []


@pytest.mark.usefixtures("android")
def test_text_from_standard_input_is_in_no_argument(fake_adb, capsys, monkeypatch):
    stdin_text(monkeypatch, JAPANESE.encode())
    run_cli(capsys, fake_adb, *STDIN_ARGV)
    assert JAPANESE.encode() not in b"".join(fake_adb.wire)


def test_a_pinned_device_pastes_through_its_transport(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    device = Device(adb_server=fake_adb.address, pin=True)
    device.paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE
    assert "host:transport-id:7" in fake_adb.requests
    after = fake_adb.requests[fake_adb.requests.index("sync:") - 1 :]
    selects = [r for r in after if r.startswith("host:transport")]
    assert selects
    assert all(r == "host:transport-id:7" for r in selects)


# --- the pin, interrupts, sanitising, deadlines and the baseline (round two) ---


def test_the_jar_is_pushed_with_time_zero(device, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    assert [p.mtime for p in fake_adb.pushes] == [0]


def test_a_helper_stream_that_ends_moves_the_pin_epoch(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.helper_fault = "reset"
    device = Device(adb_server=fake_adb.address)
    device.pin_transport()
    before = device.pin_epoch
    with pytest.raises(UiprobeError):
        device.paste_text(JAPANESE, package=SHOP)
    assert device.pin_epoch > before


def test_a_failed_send_on_the_stream_moves_the_pin_epoch(fake_adb, monkeypatch):
    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    device = Device(adb_server=fake_adb.address)
    device.pin_transport()
    before = device.pin_epoch

    def send(_self, _data):
        raise AdbError("reset", details={})

    monkeypatch.setattr(ExecStream, "send", send)
    with pytest.raises(AdbError):
        device.paste_text(JAPANESE, package=SHOP)
    assert device.pin_epoch > before


def test_a_device_replaced_under_the_same_serial_never_gets_the_removal(
    fake_adb, monkeypatch
):
    from adbwire import pin
    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    device = Device(adb_server=fake_adb.address)
    monkeypatch.setattr(pin, "REPIN_WAIT", 0.2)
    monkeypatch.setattr(pin, "REPIN_POLL", 0.05)

    def read_line(_self, _timeout=None):
        fake_adb.devices[0]["transport_id"] = 8  # another device took the serial
        android.boot_id = "11111111-2222-3333-4444-555555555555"
        raise AdbError("the stream broke", details={})

    monkeypatch.setattr(ExecStream, "read_line", read_line)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert no_removal(fake_adb)
    assert caught.value.details["jar_may_remain"] is True
    assert caught.value.message.endswith(JAR_NOTE)
    # only the identity read went through the new number, never the clean-up
    assert [c for _, _, c in fake_adb.commands if "uiprobe-clip.jar;" in c] == []


def test_the_removal_is_checked_on_its_connection_right_before_it_is_sent(
    fake_adb, monkeypatch
):
    from adbwire import adb
    from uicrawl import Device as DeviceClass

    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.helper_timeout = 60  # a pause before the key must not clear the text
    device = DeviceClass(adb_server=fake_adb.address)
    # One list in the client's own order. The server's log will not do: it can
    # lag behind the client, so a check run after the write could still pass.
    events: list[tuple] = []
    real_send = adb._send_request
    real_guard = DeviceClass._dispatch_guard

    def send_request(sock, request):
        events.append(("write", sock, request))
        answer = real_send(sock, request)
        events.append(("answered", sock, request))
        return answer

    def guard(self, epoch, dispatch):
        check = real_guard(self, epoch, dispatch)

        def run() -> None:
            events.append(("check",))
            check()

        return run

    monkeypatch.setattr(adb, "_send_request", send_request)
    monkeypatch.setattr(DeviceClass, "_dispatch_guard", guard)
    device.paste_text(JAPANESE, package=SHOP)
    checks = [at for at, event in enumerate(events) if event == ("check",)]
    # the push, the helper, the key, and the clean-up command
    assert len(checks) == 4
    services = [
        "sync:",
        f"exec:{HELPER}",
        "shell:input keyevent KEYCODE_PASTE; echo uiprobe-exit:$?",
        f"shell:{CLEANUP}",
    ]
    selector = "host:transport-id:7"
    for at, service in zip(checks, services, strict=True):
        # The check is given no socket: it is that of the connection just
        # selected, and the request has to go out on the same one.
        sock = events[at - 1][1]
        assert events[at - 2 : at + 2] == [
            ("write", sock, selector),
            ("answered", sock, selector),
            ("check",),
            ("write", sock, service),
        ]
    # and none of the four went out a second time, unchecked
    written = [event[2] for event in events if event[0] == "write"]
    assert [written.count(service) for service in services] == [1] * 4


# interrupts


def test_ctrl_c_between_the_push_and_the_helper_says_the_jar_may_remain(
    android, fake_adb, capsys, monkeypatch
):
    from adbwire.adb import AdbClient

    def open_exec(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(AdbClient, "open_exec", open_exec)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 130
    error = error_of(out)
    assert error["code"] == "interrupted"
    assert error["message"] == f"interrupted; {JAR_NOTE}"
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "set_clip",
        "jar_may_remain": True,
    }
    assert no_removal(fake_adb)  # the interrupt broke the pin: nothing sent
    assert android.helper_starts == 0


@pytest.mark.usefixtures("android")
def test_ctrl_c_in_text_mode_prints_the_same_words(fake_adb, capsys, monkeypatch):
    from adbwire.adb import AdbClient

    def open_exec(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(AdbClient, "open_exec", open_exec)
    code, out, err = run_cli(capsys, fake_adb, *paste_argv())
    assert code == 130
    assert JAR_NOTE in err
    assert JAPANESE not in err + out


def test_ctrl_c_with_a_failed_clear_says_the_text_may_remain(
    android, fake_adb, capsys, monkeypatch
):
    android.helper_fault = "error_at_clear"
    interrupt_first_read(monkeypatch)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 130
    error = error_of(out)
    assert error["details"]["clip_may_hold_text"] is True
    assert "clip_cleared" not in error["details"]
    assert error["message"] == f"interrupted; {CLIP_NOTE}"
    assert removed(fake_adb)  # the jar's removal was confirmed


@pytest.mark.usefixtures("android")
def test_ctrl_c_with_a_confirmed_clear_says_so(fake_adb, capsys, monkeypatch):
    interrupt_first_read(monkeypatch)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 130
    assert error_of(out)["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "set_clip",
        "clip_cleared": True,
    }
    assert error_of(out)["message"] == "interrupted"


@pytest.mark.usefixtures("android")
def test_ctrl_c_before_anything_was_sent_is_a_plain_interrupt(
    fake_adb, capsys, monkeypatch
):
    def foreground(_self):
        raise KeyboardInterrupt

    monkeypatch.setattr(Device, "foreground", foreground)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 130
    assert error_of(out) == {"code": "interrupted", "message": "interrupted"}


def test_a_python_caller_gets_a_keyboard_interrupt_with_the_state(
    device, android, monkeypatch
):
    from uidrive.clipboard import PasteInterrupted

    android.helper_fault = "error_at_clear"
    interrupt_first_read(monkeypatch)
    with pytest.raises(PasteInterrupted) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert isinstance(caught.value, KeyboardInterrupt)
    assert caught.value.details["clip_may_hold_text"] is True


# sanitising

SECRET = "SECRET-FROM-THE-DEVICE"  # noqa: S105 - a marker, not a password


def secret_error(kind, **details):
    def raising(*_args, **_kwargs):
        try:
            raise RuntimeError(SECRET)
        except RuntimeError as inner:
            raise kind(
                f"{SECRET} {inner}",
                details={"message": SECRET, "output": SECRET, **details},
            ) from inner

    return raising


def error_classes():
    from uiprobe.errors import (
        AdbError,
        AdbServerUnavailableError,
        DeviceNotFoundError,
        DeviceOfflineError,
        DeviceUnauthorizedError,
        DumpError,
    )

    return [
        (AdbError, {}, "the adb request failed"),
        (AdbError, {"reason": "timeout"}, "the adb request failed"),
        (DeviceOfflineError, {}, "the device is offline"),
        (
            DeviceUnauthorizedError,
            {},
            "the device has not authorized this computer",
        ),
        (AdbServerUnavailableError, {}, "the adb server cannot be reached"),
        (
            DeviceNotFoundError,
            {"reason": "pin_not_proven"},
            "the device is gone, or is not the one that was chosen",
        ),
        (
            DumpError,
            {"device_reason": SECRET},
            "the screen could not be read (uiautomator dump failed)",
        ),
    ]


@pytest.mark.parametrize("index", range(7))
@pytest.mark.parametrize("stage", ["guard", "helper"])
def test_every_error_class_leaves_with_a_fixed_message(
    device, monkeypatch, index, stage
):
    from adbwire.adb import ExecStream

    kind, details, message = error_classes()[index]
    target = (Device, "foreground") if stage == "guard" else (ExecStream, "read_line")
    monkeypatch.setattr(*target, secret_error(kind, **details))
    timed_out = stage == "helper" and details.get("reason") == "timeout"
    with pytest.raises(UiprobeError if timed_out else kind) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    error = caught.value
    assert isinstance(error, UiprobeError)
    assert timed_out or error.message.startswith(message)
    assert SECRET not in json.dumps(
        _error_object(error.code, error.message, error.details)
    ) + str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.details["via"] == "clipboard"
    assert set(error.details) <= {
        "command", "via", "step", "reason", "clip_cleared", "clip_may_hold_text",
        "jar_may_remain",
    }  # fmt: skip


def test_a_pin_failure_leaves_with_a_fixed_message(device, fake_adb):
    device._broken = (SECRET, {"serial": SERIAL, "message": SECRET})
    from uiprobe.errors import DeviceNotFoundError

    with pytest.raises(DeviceNotFoundError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert SECRET not in json.dumps(
        _error_object(caught.value.code, caught.value.message, caught.value.details)
    )
    assert caught.value.__context__ is None
    assert fake_adb.requests == ["host:devices-l"]


def test_a_dump_failure_in_the_guard_has_no_device_text(android, fake_adb, capsys):
    android.fail_dump(1)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 11
    assert "idle state" not in out
    assert error_of(out)["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "dump_failed",
    }


# deadlines


def fake_clock(device, monkeypatch) -> list[float]:
    """Give `device` a clock that moves only when the test says so."""
    from adbwire import pin
    from stateset import clipboard

    now = [1000.0]
    device._clock = lambda: now[0]
    monkeypatch.setattr(clipboard, "_monotonic", lambda: now[0])
    monkeypatch.setattr(pin, "_monotonic", lambda: now[0])
    return now


def test_a_slow_read_before_the_key_means_the_key_is_not_sent(
    device, android, fake_adb, monkeypatch
):
    now = fake_clock(device, monkeypatch)
    real = type(device)._recheck

    def slow(self, package, before, state):
        found = real(self, package, before, state)
        now[0] += 11.0  # the reads took eleven seconds
        return found

    monkeypatch.setattr(type(device), "_recheck", slow)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "paste"
    assert caught.value.details["clip_cleared"] is True
    assert not [i for i in android.inputs if i.kind == "key"]
    assert removed(fake_adb)


def test_a_delayed_handshake_cannot_let_the_key_go_late(
    device, android, fake_adb, monkeypatch
):
    from adbwire import pin

    now = fake_clock(device, monkeypatch)
    late = [0.0]
    monkeypatch.setattr(pin, "_monotonic", lambda: now[0] + late[0])
    real = type(device)._recheck

    def recheck(self, package, before, state):
        found = real(self, package, before, state)
        late[0] = 16.0  # the key's own connection took until second 16
        return found

    monkeypatch.setattr(type(device), "_recheck", recheck)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert not [i for i in android.inputs if i.kind == "key"]
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_the_check_afterwards_is_inside_the_route_limit(device, android, monkeypatch):
    now = fake_clock(device, monkeypatch)
    real = type(device)._remove_helper

    def remove(self):
        done = real(self)
        now[0] += 100.0  # the route's 60 seconds are over by the check
        return done

    monkeypatch.setattr(type(device), "_remove_helper", remove)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "verify"
    assert shown(android) == JAPANESE
    assert caught.value.details["clip_cleared"] is True


def test_partial_reads_do_not_extend_a_read(fake_adb):
    import time as clock

    from adbwire.adb import AdbClient, ServerAddress
    from uiprobe.errors import AdbError

    FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True,
        transport_id=7, strict=False,
    )  # fmt: skip

    def drip(stream) -> None:
        for _ in range(60):  # a byte every 0.05 s, never a line feed
            stream.send(b"x")
            fake_adb._stop.wait(0.05)

    fake_adb.on_stream(SERIAL, "drip", drip)
    host, port = fake_adb.address.removeprefix("tcp:").rsplit(":", 1)
    client = AdbClient(ServerAddress(host, int(port)), timeout=5)
    with client.open_exec(SERIAL, "drip") as stream:
        started = clock.perf_counter()
        with pytest.raises(AdbError):
            stream.read_line(timeout=0.4)
        assert clock.perf_counter() - started < 1.0


# the baseline


def test_autofill_before_the_key_is_refused_before_the_key(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.paste_transform = lambda old, _clip: old  # the key would be ignored

    def autofill() -> None:  # the very text that is being pasted appears
        android._screens["main"] = form(query(text=JAPANESE))[0]

    android.helper_hook = autofill
    late_refusal(capsys, fake_adb, android, "focus_changed", text=JAPANESE)


def test_a_selected_a_replaced_by_aa_is_not_verified(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="A", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_transform = lambda _old, clip: clip  # the selection is replaced
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="AA"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "selection_replaced")


def test_a_mark_that_composes_across_the_border_is_not_verified(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="e", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_transform = lambda _old, _clip: "é"  # e + U+0301, composed
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="́"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


# --- round four: the field's hint, text, password flag and neighbours ---


def screen_with(*elements: El) -> Screen:
    return Screen("again", f"{SHOP}/.Main", elements)


def field(
    *,
    text: str = "",
    hint: str = "Search",
    rid: str = FIELD,
    password: bool = False,
    desc: str = "",
) -> El:
    return El(
        (10, 100, 300, 160),
        text=text,
        desc=desc,
        hint=hint,
        rid=rid,
        cls=EDIT,
        focusable=True,
        focused=True,
        password=password,
    )


def swap_at_helper_start(fake_adb, first: tuple[El, ...], then: tuple[El, ...]):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (Screen("main", f"{SHOP}/.Main", first), screen_with(*then)),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.helper_hook = lambda: android.show("again")
    return android


@pytest.mark.parametrize("rid", [FIELD, ""])
def test_a_field_that_differs_only_in_its_hint_is_refused(fake_adb, capsys, rid):
    android = swap_at_helper_start(
        fake_adb, (field(rid=rid),), (field(rid=rid, hint="Card number"),)
    )
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_a_field_that_differs_only_in_its_text_is_refused(fake_adb, capsys):
    android = swap_at_helper_start(fake_adb, (field(text="abc"),), (field(text="abd"),))
    late_refusal(capsys, fake_adb, android, "focus_changed", text="abc")


def test_a_password_field_in_the_same_place_is_refused_before_the_key(fake_adb, capsys):
    android = swap_at_helper_start(fake_adb, (field(),), (field(password=True),))
    late_refusal(capsys, fake_adb, android, "password_field")


def test_a_password_field_after_the_key_is_not_verified(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (
            Screen("main", f"{SHOP}/.Main", (field(),)),
            screen_with(field(password=True)),
        ),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_then_show = "again"  # a password field takes the focus at once
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "not_verified"
    assert error["details"]["why"] == "field_changed"


def label(text: str, y: int) -> El:
    return El((10, y, 300, y + 30), text=text)


@pytest.mark.parametrize("which", ["previous", "next"])
def test_a_different_neighbouring_label_is_refused(fake_adb, capsys, which):
    before, after = label("Name", 10), label("Hint line", 200)
    other = label("Card number", 10) if which == "previous" else label("Expiry", 200)
    first = (before, field(), after)
    then = (other, field(), after) if which == "previous" else (before, field(), other)
    android = swap_at_helper_start(fake_adb, first, then)
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_a_neighbour_with_only_a_content_description_counts(fake_adb, capsys):
    tagged = El((10, 10, 300, 40), desc="Billing")
    other = El((10, 10, 300, 40), desc="Shipping")
    android = swap_at_helper_start(fake_adb, (tagged, field()), (other, field()))
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_a_field_with_no_neighbours_still_passes(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, (Screen("main", f"{SHOP}/.Main", (field(),)),),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_neighbours_are_the_nearest_labelled_siblings_and_ancestor_siblings():
    from uidrive.clipboard import _neighbours
    from uiprobe.model import Bounds, Element

    def el(i, parent, text="", desc="", cls="android.view.View"):
        return Element(
            id=f"e{i}", parent=None if parent is None else f"e{parent}",
            class_name=cls, bounds=Bounds(0, 0, 1, 1), text=text, content_desc=desc,
        )  # fmt: skip

    elements = [
        el(1, None),  # root
        el(2, 1, text="far before"),  # a sibling of an ancestor, not the nearest
        el(3, 1, text="  "),  # blank: not a label
        el(4, 1, desc="Billing"),  # the nearest before, an ancestor's sibling
        el(5, 1),  # the ancestor (a container)
        el(6, 5, text="other child before"),  # a sibling of the field
        el(7, 5, cls="android.widget.EditText"),  # the field
        el(8, 6, text="a child of a sibling: not a neighbour"),
        el(9, 5, text="Hint line"),  # the nearest after
        el(10, 1, text="after the container"),
        el(11, None, text="another window"),
    ]
    field = elements[6]
    assert _neighbours(elements, field) == (
        ("other child before", ""),
        ("Hint line", ""),
    )
    # without the sibling labels the ancestor's siblings are reached
    trimmed = [e for e in elements if e.id not in {"e6", "e9"}]
    assert _neighbours(trimmed, field) == (("", "Billing"), ("after the container", ""))
    assert _neighbours([elements[0], elements[6]], field) == (None, None)


def twin_screens(**second) -> tuple[Screen, ...]:
    other = El(
        (10, 300, 300, 360),
        hint="Search",
        rid=FIELD,
        cls=EDIT,
        focusable=True,
        **second,
    )
    return (Screen("main", f"{SHOP}/.Main", (field(), other)),)


def test_two_fields_the_same_in_everything_are_refused(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, twin_screens(), start="main", clipboard=True, transport_id=7
    )
    error = refusal_code(capsys, fake_adb, "field_not_unique")
    assert error["details"]["count"] == 2
    sent_nothing(fake_adb, android)


def refusal_code(capsys, fake_adb, reason: str) -> dict:
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert (code, err) == (12, "")
    error = error_of(out)
    assert error["details"]["reason"] == reason
    assert JAPANESE not in out
    return error


@pytest.mark.parametrize(
    "difference",
    [{"hint": "Other"}, {"text": "typed"}, {"rid": f"{SHOP}:id/other"}],
)
def test_a_field_that_differs_in_one_thing_is_not_a_twin(fake_adb, difference):
    other = El(
        (10, 300, 300, 360),
        hint=difference.get("hint", "Search"),
        text=difference.get("text", ""),
        rid=difference.get("rid", FIELD),
        cls=EDIT,
        focusable=True,
    )
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (Screen("main", f"{SHOP}/.Main", (field(), other)),),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert android.clipboard == ""


def test_two_equal_fields_with_different_neighbours_are_not_twins(fake_adb):
    other = El((10, 300, 300, 360), hint="Search", rid=FIELD, cls=EDIT, focusable=True)
    screens = (
        Screen(
            "main",
            f"{SHOP}/.Main",
            (label("First", 10), field(), label("Second", 250), other),
        ),
    )
    android = FakeAndroid(
        fake_adb, SERIAL, screens, start="main", clipboard=True, transport_id=7
    )
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert android.clipboard == ""


def test_a_twin_that_appears_before_the_key_is_refused(fake_adb, capsys):
    swapped = swap_at_helper_start(
        fake_adb,
        (field(),),
        (
            field(),
            El((10, 300, 300, 360), hint="Search", rid=FIELD, cls=EDIT, focusable=True),
        ),
    )
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 12
    assert error_of(out)["details"]["reason"] == "field_not_unique"
    assert error_of(out)["details"]["step"] == "paste"
    assert not [i for i in swapped.inputs if i.kind == "key"]
    assert swapped.clipboard == ""


# --- round five: reasons, validation context, normalised replacements, counters ---


@pytest.mark.parametrize("stage", ["guard", "helper"])
@pytest.mark.usefixtures("android")
def test_a_raw_reason_from_the_os_is_not_kept(device, monkeypatch, stage):
    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    target = (Device, "foreground") if stage == "guard" else (ExecStream, "read_line")
    raw = "[Errno 111] Connection refused: SECRET-OS-TEXT"
    monkeypatch.setattr(*target, secret_error(AdbError, reason=raw))
    with pytest.raises(AdbError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert "reason" not in caught.value.details
    assert "SECRET" not in json.dumps(
        _error_object(caught.value.code, caught.value.message, caught.value.details)
    )


@pytest.mark.usefixtures("android")
def test_a_known_reason_is_still_kept(device, monkeypatch):
    from uiprobe.errors import AdbError

    monkeypatch.setattr(Device, "foreground", secret_error(AdbError, reason="timeout"))
    with pytest.raises(AdbError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "timeout"


@pytest.mark.parametrize(
    ("text", "package", "kind"),
    [
        ("", SHOP, ValueError),
        ("a\nb", SHOP, ValueError),
        ("x", "not a package", ValueError),
        (5, SHOP, TypeError),
        ("x", 5, TypeError),
    ],
)
def test_a_validation_error_inside_an_except_block_has_no_context(
    device, text, package, kind
):
    try:
        raise RuntimeError("the caller's own trouble")
    except RuntimeError:
        with pytest.raises(kind) as caught:
            device.paste_text(text, package=package)
    assert caught.value.__context__ is None


def test_a_helper_that_is_not_pinned_has_no_context_either(device, monkeypatch):
    from adbguest import clipjar

    monkeypatch.setattr(clipjar, "build_jar", lambda: b"other")
    try:
        raise RuntimeError("the caller's own trouble")
    except RuntimeError:
        with pytest.raises(UiprobeError) as caught:
            device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.__context__ is None


def test_a_selected_e_acute_replaced_through_a_normalising_field(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="\u00e9", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    # the field shows the text in NFC: "e" + U+0301 composes into one character
    android.paste_transform = lambda _old, _clip: "\u00e9\u00e9"
    code, out, _ = run_cli(
        capsys, fake_adb, "--json", *paste_argv(text="\u00e9e\u0301")
    )
    assert code == 14
    details = error_of(out)["details"]
    assert details["reason"] == "not_verified"
    assert details["why"] == "normalisation"


def test_a_normalised_selection_is_not_a_text_difference(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="\u00e9", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_transform = lambda _old, _clip: "\u00e9"  # the selection is gone
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="e\u0301"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


def test_a_clean_text_still_gets_a_certain_verdict(fake_adb, capsys):
    # nothing is outside NFC here: the verdicts do not change
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="abc", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_limit = 5
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "text_cut"
    assert android.clipboard == ""


def test_a_character_counter_that_changes_after_the_paste_is_not_a_failure(fake_adb):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(), El((10, 10, 300, 60), text="0/100")),
        start="main",
        clipboard=True,
        transport_id=7,
    )

    def count() -> None:  # the neighbour label follows the length
        screen = android._screens["main"]
        android._screens["main"] = replace(
            screen,
            elements=tuple(
                replace(e, text="6/100") if e.text == "0/100" else e
                for e in screen.elements
            ),
        )

    android.after_paste = count
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_a_changing_counter_before_the_key_is_still_refused(fake_adb, capsys):
    first = (field(), label("0/100", 200))
    then = (field(), label("5/100", 200))
    android = swap_at_helper_start(fake_adb, first, then)
    late_refusal(capsys, fake_adb, android, "focus_changed")


# --- round five, part two: the field's own content description, the time cap,
# --- the one clean-up command ---


def test_a_field_whose_content_description_changed_is_refused(fake_adb, capsys):
    android = swap_at_helper_start(
        fake_adb,
        (field(desc="Billing address"),),
        (field(desc="Shipping address"),),
    )
    late_refusal(capsys, fake_adb, android, "focus_changed")


def test_a_field_whose_content_description_changes_after_the_key_is_not_verified(
    fake_adb, capsys
):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (
            Screen("main", f"{SHOP}/.Main", (field(desc="Billing address"),)),
            screen_with(field(desc="Shipping address")),
        ),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    android.paste_then_show = "again"
    error = failure(capsys, fake_adb)
    assert error["details"]["why"] == "field_changed"


def test_fields_that_differ_only_in_content_description_are_not_twins(fake_adb):
    other = El(
        (10, 300, 300, 360), hint="Search", rid=FIELD, cls=EDIT, focusable=True,
        desc="Shipping address",
    )  # fmt: skip
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (Screen("main", f"{SHOP}/.Main", (field(desc="Billing address"), other)),),
        start="main",
        clipboard=True,
        transport_id=7,
    )
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert android.clipboard == ""


def test_the_cap_from_the_dump_to_the_key_is_a_number():
    from uidrive.clipboard import KEY_AFTER_DUMP

    assert KEY_AFTER_DUMP == 3.0


def test_eight_seconds_after_the_check_the_key_is_not_sent(
    device, android, fake_adb, monkeypatch
):
    now = fake_clock(device, monkeypatch)
    real = type(device)._recheck

    def recheck(self, package, before, state):
        found = real(self, package, before, state)
        now[0] += 8.0  # the key waited eight seconds after the last dump
        return found

    monkeypatch.setattr(type(device), "_recheck", recheck)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "paste"
    assert "3 seconds" in caught.value.message
    assert not [i for i in android.inputs if i.kind == "key"]
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_two_seconds_after_the_check_the_key_still_goes(device, android, monkeypatch):
    now = fake_clock(device, monkeypatch)
    real = type(device)._recheck

    def recheck(self, package, before, state):
        found = real(self, package, before, state)
        now[0] += 2.0
        return found

    monkeypatch.setattr(type(device), "_recheck", recheck)
    device.paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_the_key_is_stopped_on_its_connection_after_the_cap(
    device, android, monkeypatch
):
    from adbwire import pin

    now = fake_clock(device, monkeypatch)
    late = [0.0]
    monkeypatch.setattr(pin, "_monotonic", lambda: now[0] + late[0])
    real = type(device)._recheck

    def recheck(self, package, before, state):
        found = real(self, package, before, state)
        late[0] = 4.0  # the key's handshake took until second 4 after the dump
        return found

    monkeypatch.setattr(type(device), "_recheck", recheck)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert not [i for i in android.inputs if i.kind == "key"]


def test_the_cleanup_is_one_command_that_names_no_serial_in_its_output(
    device, fake_adb
):
    device.paste_text(JAPANESE, package=SHOP)
    cleanups = [c for _, _, c in fake_adb.commands if "clip.jar" in c and "rm -f" in c]
    assert cleanups == [CLEANUP]
    assert SERIAL not in CLEANUP  # the command carries the boot id, not the serial
    assert [c for _, _, c in fake_adb.commands].count("[ -e") == 0


def test_a_mismatch_in_the_cleanup_command_is_a_warning_and_removes_nothing(
    android, fake_adb, capsys
):
    android.helper_keeps_jar = True
    android.cleanup_sees_another_device = True
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0
    assert json.loads(out)["warnings"] == [JAR_NOTE]
    assert DEVICE_JAR in android._files  # nothing was removed
    assert SERIAL not in out + err


def test_a_mismatch_in_the_cleanup_command_is_part_of_an_error(
    android, fake_adb, capsys
):
    android.helper_keeps_jar = True
    android.cleanup_sees_another_device = True
    android.paste_limit = 3
    error = failure(capsys, fake_adb)
    assert error["details"]["jar_may_remain"] is True
    assert error["message"].endswith(JAR_NOTE)
    assert DEVICE_JAR in android._files
    assert SERIAL not in json.dumps(error)


def test_a_failed_cleanup_command_is_reported_as_unconfirmed(android, fake_adb, capsys):
    from tests.adbwire.fake_adb_server import Fail

    android.override(re.compile(r"^if \[ .*uiprobe-rm"), Fail("SECRET-FAILURE"))
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0  # the paste worked and was checked
    assert json.loads(out)["warnings"] == [JAR_NOTE]
    assert "SECRET" not in out + err


def test_a_denied_unlink_inside_the_cleanup_command_is_unconfirmed(device, android):
    android.jar_rm_denied = android.helper_keeps_jar = True
    assert device.paste_text(JAPANESE, package=SHOP).jar_removed is False


def test_a_device_without_a_boot_id_is_refused_before_anything_is_pushed(
    fake_adb, capsys
):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    android.boot_id = None
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    error = error_of(out)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "no_boot_id",
    }
    assert error["message"] == (
        "the device's boot id could not be read, so the device cannot be proven"
        " later and the helper is not sent; nothing was sent"
    )
    sent_nothing(fake_adb, android)


@pytest.mark.usefixtures("android")
def test_the_boot_id_is_in_no_output(android, fake_adb, capsys):
    android.jar_rm_denied = android.helper_keeps_jar = True
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0
    assert BOOT not in out + err
    assert SERIAL not in out + err
    android.paste_limit = 3
    error = failure(capsys, fake_adb)
    assert BOOT not in json.dumps(error)


def test_a_missing_password_attribute_refuses(android, fake_adb, capsys):
    android.omit_attributes = {"password"}
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "password_field"
    assert error["message"] == (
        "the dump does not say that the focused field is not a password field;"
        " nothing was sent"
    )
    sent_nothing(fake_adb, android)


def test_an_activity_that_cannot_be_told_refuses(
    android, fake_adb, capsys, monkeypatch
):
    monkeypatch.setattr(Device, "foreground", lambda _self: SHOP)
    monkeypatch.setattr(Device, "_component_and_focus", lambda _self: (None, None))
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "activity_unknown"
    sent_nothing(fake_adb, android)


def test_an_activity_of_another_package_refuses(android, fake_adb, capsys, monkeypatch):
    monkeypatch.setattr(
        Device, "_trusted_component", lambda _self: ("com.example.other", ".Main")
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    sent_nothing(fake_adb, android)


# --- timing: the cap counts from the dump request, and success has a deadline ---


def test_a_slow_unlink_of_the_dump_file_does_not_hide_a_stale_screen(
    device, android, fake_adb, monkeypatch
):
    now = fake_clock(device, monkeypatch)
    real = type(device)._shell

    def shell(self, command, *, read_only=False):
        dump_file = command.startswith("rm -f /data/local/tmp/uiprobe-")
        if dump_file and command.endswith(".xml") and android.dumps == 2:
            now[0] += 8.0  # the dump right before the key
        return real(self, command, read_only=read_only)

    monkeypatch.setattr(type(device), "_shell", shell)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "paste"
    assert not [i for i in android.inputs if i.kind == "key"]
    assert removed(fake_adb)


def test_a_pause_in_the_comparison_is_no_success_past_the_limit(
    device, android, monkeypatch
):
    from uidrive import clipboard

    now = fake_clock(device, monkeypatch)
    real = clipboard._judge_paste

    def judge(*args):
        now[0] += 61.0  # the comparison paused for 61 seconds
        return real(*args)

    monkeypatch.setattr(clipboard, "_judge_paste", judge)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "verify"
    assert shown(android) == JAPANESE


# --- normalised joined replacements ---


def test_cafex_with_x_replaced_through_a_combining_mark_is_not_verified(
    fake_adb, capsys
):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="CafeX", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    # the selected X is replaced; the field shows the joined text normalised
    android.paste_transform = lambda _old, _clip: "Café noir"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="́ noir"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


def test_a_combining_mark_selection_is_not_a_cut(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="e", hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    # all three characters were taken; the field shows two after composing
    android.paste_transform = lambda _old, _clip: "éx"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="́x"))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "not_verified"


# --- design B: the whole visible content of the window must stay the same ---


def box(desc: str, *inside: El) -> tuple[El, ...]:
    """A container with a content description holding `inside` (the fake nests
    what follows a scrollable element)."""
    group = El(
        (0, 0, 320, 640), cls="android.view.ViewGroup", desc=desc, scrollable=True
    )
    return (group, *inside)


def screen_changed(capsys, fake_adb, android) -> dict:
    error = late_refusal(capsys, fake_adb, android, "screen_changed")
    assert error["message"] == (
        "the screen changed after it was checked; the paste key was not sent;"
        " try again on a still screen, or use plain uidrive type for ASCII text"
    )
    return error


def test_a_parent_label_that_changes_is_a_changed_screen(fake_adb, capsys):
    android = swap_at_helper_start(
        fake_adb, box("Billing address", field()), box("Shipping address", field())
    )
    screen_changed(capsys, fake_adb, android)


def test_a_far_label_beside_an_ancestor_that_changes_is_a_changed_screen(
    fake_adb, capsys
):
    # not the nearest labelled neighbour: only the whole-window comparison sees it
    android = swap_at_helper_start(
        fake_adb,
        (label("Billing", 10), label("Name", 60), *box("", field())),
        (label("Shipping", 10), label("Name", 60), *box("", field())),
    )
    screen_changed(capsys, fake_adb, android)


def test_a_section_header_that_changes_is_a_changed_screen(fake_adb, capsys):
    header = lambda text: El((0, 0, 320, 30), text=text, cls="android.widget.TextView")  # noqa: E731
    android = swap_at_helper_start(
        fake_adb,
        (header("Delivery"), label("Street", 40), field(), label("City", 300)),
        (header("Billing"), label("Street", 40), field(), label("City", 300)),
    )
    screen_changed(capsys, fake_adb, android)


def test_a_clock_that_changes_is_a_changed_screen(fake_adb, capsys):
    android = swap_at_helper_start(
        fake_adb,
        (label("12:00", 0), label("Name", 40), field(), label("City", 300)),
        (label("12:01", 0), label("Name", 40), field(), label("City", 300)),
    )
    error = screen_changed(capsys, fake_adb, android)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "screen_changed",
        "package": SHOP,
        "package_from": "given",
        "clip_cleared": True,
        "step": "paste",
    }


def test_an_unchanged_screen_passes(fake_adb):
    screens = (label("12:00", 0), label("Name", 40), field(), label("City", 300))
    android = FakeAndroid(
        fake_adb, SERIAL, (Screen("main", f"{SHOP}/.Main", screens),),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_the_fields_own_text_is_not_part_of_the_screen_comparison(fake_adb, capsys):
    # the field's text is compared on its own (focus_changed), not as content
    android = swap_at_helper_start(fake_adb, (field(text="a"),), (field(text="b"),))
    late_refusal(capsys, fake_adb, android, "focus_changed", text="a")


# --- round six: state flags, a fresh proof at each step, stdin, hint and length ---


def radio(text: str, y: int, *, checked: bool) -> El:
    return El((10, y, 300, y + 30), text=text, checkable=True, checked=checked, go=None)


def test_radio_buttons_that_exchange_their_checked_states_are_a_changed_screen(
    fake_adb, capsys
):
    first = (radio("Billing", 10, checked=True), radio("Shipping", 50, checked=False))
    then = (radio("Billing", 10, checked=False), radio("Shipping", 50, checked=True))
    android = swap_at_helper_start(fake_adb, (*first, field()), (*then, field()))
    error = late_refusal(capsys, fake_adb, android, "screen_changed")
    assert error["details"]["step"] == "paste"


def tab(*, chosen: bool) -> El:
    return El((10, 10, 100, 40), text="Tab", selected=chosen)


def send_button(*, on: bool) -> El:
    return El((10, 10, 100, 40), text="Send", enabled=on)


def test_a_selected_state_that_changes_is_a_changed_screen(fake_adb, capsys):
    android = swap_at_helper_start(
        fake_adb, (tab(chosen=True), field()), (tab(chosen=False), field())
    )
    late_refusal(capsys, fake_adb, android, "screen_changed")


def test_an_element_that_becomes_disabled_is_a_changed_screen(fake_adb, capsys):
    android = swap_at_helper_start(
        fake_adb, (send_button(on=True), field()), (send_button(on=False), field())
    )
    late_refusal(capsys, fake_adb, android, "screen_changed")


NEW_BOOT = "11111111-2222-3333-4444-555555555555"


def swapped_device(fake_adb) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )


def test_a_swap_before_the_upload_sends_no_jar_no_text_and_no_key(fake_adb, capsys):
    android = swapped_device(fake_adb)
    android.dump_hooks[1] = lambda: setattr(android, "boot_id", NEW_BOOT)
    code, out, err = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    error = error_of(out)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "reason": "device_changed",
        "step": "push",
    }
    assert error["message"] == (
        "the device is not the one that was proven (its boot id differs or cannot"
        " be read); nothing more was sent"
    )
    assert fake_adb.pushes == []
    assert android.helper_starts == 0
    assert android.clipboard is None
    assert not [i for i in android.inputs if i.kind == "key"]
    assert BOOT not in out + err
    assert NEW_BOOT not in out + err


def test_a_swap_before_the_helper_gets_its_text_sends_no_text(fake_adb, capsys):
    android = swapped_device(fake_adb)
    android.clipboard = "kept"
    android.helper_hook = lambda: setattr(android, "boot_id", NEW_BOOT)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    assert error_of(out)["details"]["reason"] == "device_changed"
    assert error_of(out)["details"]["step"] == "set_clip"
    assert JAPANESE.encode() not in b"".join(fake_adb.wire)
    assert android.clipboard == "kept"  # the text never reached the helper
    assert android.clipboard_log == []
    assert not [i for i in android.inputs if i.kind == "key"]
    assert NEW_BOOT not in out


def test_a_swap_before_the_key_sends_no_key(fake_adb, capsys):
    android = swapped_device(fake_adb)
    android.text_hook = lambda: setattr(android, "boot_id", NEW_BOOT)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    error = error_of(out)
    assert error["details"]["reason"] == "device_changed"
    assert error["details"]["step"] == "paste"
    assert error["details"]["jar_may_remain"] is True  # nothing was unlinked there
    assert not [i for i in android.inputs if i.kind == "key"]
    assert no_removal(fake_adb)
    assert NEW_BOOT not in out
    assert BOOT not in out


def test_an_unreadable_boot_id_stops_the_step(fake_adb, capsys):
    android = swapped_device(fake_adb)
    android.dump_hooks[1] = lambda: setattr(android, "boot_id", None)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    assert error_of(out)["details"]["reason"] == "device_changed"
    assert fake_adb.pushes == []


def test_invalid_utf8_on_stdin_is_a_usage_error_without_context(monkeypatch):
    from uidrive.cli.commands import _stdin_text
    from uiprobe._clishared import _UsageError

    stdin_text(monkeypatch, b"ab\xff\xfecd")
    with pytest.raises(_UsageError) as caught:
        _stdin_text()
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert "not valid UTF-8" in str(caught.value)


@pytest.mark.usefixtures("android")
def test_invalid_utf8_on_stdin_through_the_cli(fake_adb, capsys, monkeypatch):
    stdin_text(monkeypatch, b"\xff")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *STDIN_ARGV)
    assert code == 2
    assert "not valid UTF-8" in error_of(out)["message"]
    assert fake_adb.requests == []


def test_a_field_that_clears_to_its_hint_is_judged_for_both_readings(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="A", hint="AB")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    # the field ends up showing its hint "AB" as its text
    android.paste_transform = lambda _old, _clip: "AB"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="BCDE"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "hint_ambiguous")


def test_a_clean_hint_is_not_ambiguous_after_the_paste(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="", hint="Search")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_a_long_text_with_a_possible_joined_normalisation_is_not_verified(
    fake_adb, capsys
):
    base = "x" * 40 + "e"  # 41 characters: too long for the joined search
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text=base, hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    # the paste is a combining mark; the field shows it composed into the e
    android.paste_transform = lambda _old, _clip: "x" * 40 + "é"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="́"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


def test_a_long_plain_text_still_gets_a_certain_verdict(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="x" * 50, hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_limit = 52
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="abcd"))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "text_cut"


# --- round seven: the order before the key, the pin's words, long compositions ---


@pytest.mark.usefixtures("android")
def test_nothing_but_the_key_follows_the_final_comparison(device, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    services = [r for r in fake_adb.requests if r.split(":")[0] in {"shell", "exec"}]
    key = services.index("shell:input keyevent KEYCODE_PASTE; echo uiprobe-exit:$?")
    # right before the key: the activity read that ends the final capture
    assert services[key - 1] == "shell:dumpsys window"
    # the proof (an identity read) comes before the final dump, not after it
    final_dump = max(
        i for i, r in enumerate(services[:key]) if r.startswith("shell:uiautomator")
    )
    proofs = [i for i, r in enumerate(services[:key]) if r.startswith("shell:getprop")]
    assert proofs[-1] < final_dump


def test_a_slow_proof_cannot_carry_the_text_past_the_route_limit(
    device, android, fake_adb, monkeypatch
):
    now = fake_clock(device, monkeypatch)
    real = type(device)._prove_boot

    def prove(self, state):
        real(self, state)
        if state.step == "set_clip":
            now[0] += 61.0  # the proof before the text took 61 seconds

    monkeypatch.setattr(type(device), "_prove_boot", prove)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert caught.value.details["step"] == "set_clip"
    assert JAPANESE.encode() not in b"".join(fake_adb.wire)
    assert android.clipboard in (None, "")


def test_a_slow_proof_before_the_key_sends_no_key(device, android, monkeypatch):
    now = fake_clock(device, monkeypatch)
    real = type(device)._prove_boot

    def prove(self, state):
        real(self, state)
        if state.step == "paste":
            now[0] += 61.0

    monkeypatch.setattr(type(device), "_prove_boot", prove)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.details["reason"] == "deadline"
    assert not [i for i in android.inputs if i.kind == "key"]


def test_a_failed_pin_after_a_swap_shows_no_identifier_to_a_later_read(fake_adb):
    from uiprobe.errors import DeviceNotFoundError

    android = swapped_device(fake_adb)
    android.dump_hooks[1] = lambda: setattr(android, "boot_id", NEW_BOOT)
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(UiprobeError):
        device.paste_text(JAPANESE, package=SHOP)
    with pytest.raises(DeviceNotFoundError) as later:
        device.foreground()  # a later read through the same object
    shown_text = json.dumps(
        _error_object(later.value.code, later.value.message, later.value.details)
    ) + str(later.value)
    assert SERIAL not in shown_text
    assert NEW_BOOT not in shown_text
    assert BOOT not in shown_text
    assert "transport" not in shown_text


def test_a_composition_of_class_zero_marks_is_not_a_text_difference(fake_adb, capsys):
    # Bengali U+09C7 + U+09BE compose into U+09CB; neither is a combining mark
    # with a class, and the text is longer than the exhaustive search takes
    base = "x" * 39 + "a" + "া"
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text=base, hint="")), start="main",
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_transform = lambda _old, _clip: "x" * 39 + "ো"
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="ে"))
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "normalisation")


def test_the_joined_search_finds_a_composition_near_the_front_and_the_back():
    from uidrive.clipboard import _could_compose

    long = "y" * 60
    # at the end of the earlier text
    assert _could_compose(long + "e", "́", long + "é")
    # in the middle: a selected character replaced by a mark that composes
    assert _could_compose(long + "a" + "া" + long, "ে", long + "ো" + long)
    # nothing composes: a plain cut or difference is not ruled out as normalisation
    assert not _could_compose(long, "abcd", long + "ab")
    assert not _could_compose(long, "abcd", long + "xy")


# --- round eight: real emulator dumps, hint-less dumps, the compiled files ---

DATA = Path(__file__).resolve().parent.parent / "data" / "clipboard"


def field_from(name: str, *, hints: bool):
    """A `_Field` read from a dump of an emulator trial (structure kept, the text
    is the test text)."""
    from uidrive.clipboard import _chain, _Field, _neighbours, _Where, _window_content
    from uiprobe.model import parse_uiautomator_dump

    elements = parse_uiautomator_dump((DATA / name).read_bytes()).elements
    found = next(e for e in elements if "focused" in e.flags)
    where = _Where(
        ("w",), ("pkg", "act"), _chain(elements, found), _neighbours(elements, found)
    )
    return _Field(found, hints, where, _window_content(elements, found))


def test_the_clear_button_that_narrows_the_field_is_the_same_field():
    from uidrive.clipboard import _same_after

    before = field_from("api36_before.xml", hints=True)
    after = field_from("api36_after.xml", hints=True)
    assert before.element.bounds.to_list() == [48, 24, 320, 96]
    assert after.element.bounds.to_list() == [48, 24, 264, 96]
    assert before.identity != after.identity  # the old comparison said "changed"
    assert _same_after(before, after)


def test_the_api28_clear_button_is_the_same_field_too():
    from uidrive.clipboard import _same_after

    before = field_from("api28_before.xml", hints=False)
    after = field_from("api28_after_pasted_once.xml", hints=False)
    assert before.element.bounds.to_list() != after.element.bounds.to_list()
    assert _same_after(before, after)


def test_a_field_elsewhere_with_the_same_attributes_is_not_the_same_after():
    from uidrive.clipboard import _same_after

    before = field_from("api36_before.xml", hints=True)
    after = field_from("api36_after.xml", hints=True)
    far = replace(after.element, bounds=replace(after.element.bounds, left=0, right=1))
    moved = replace(
        after, element=replace(far, bounds=replace(far.bounds, top=500, bottom=600))
    )
    assert not _same_after(before, moved)  # no overlap with the earlier place


@pytest.mark.parametrize(
    "difference",
    [{"hint": "Other"}, {"content_desc": "Other"}, {"resource_id": "x:id/other"}],
)
def test_a_field_with_another_attribute_is_not_the_same_after(difference):
    from uidrive.clipboard import _same_after

    before = field_from("api36_before.xml", hints=True)
    after = field_from("api36_after.xml", hints=True)
    other = replace(after, element=replace(after.element, **difference))
    assert not _same_after(before, other)


def test_the_api36_first_paste_replaced_the_placeholder():
    from uidrive.clipboard import _placeholder_replaced, _same_after

    before = field_from("api36_before.xml", hints=True)
    after = field_from("api36_after.xml", hints=True)
    assert before.element.text == before.element.hint  # the placeholder as text
    sent = after.element.text
    assert _same_after(before, after)
    assert _placeholder_replaced(before, after, sent)
    # the placeholder followed by the paste, or another text, is not that
    assert not _placeholder_replaced(
        before,
        replace(after, element=replace(after.element, text="Search settings" + sent)),
        sent,
    )
    assert not _placeholder_replaced(before, after, "something else")


def test_the_api28_first_paste_replaced_the_placeholder():
    from uidrive.clipboard import _placeholder_replaced, _same_after

    before = field_from("api28_before.xml", hints=False)
    after = field_from("api28_after_pasted_once.xml", hints=False)
    assert _same_after(before, after)
    assert _placeholder_replaced(before, after, after.element.text)
    assert not _placeholder_replaced(before, after, "something else")


def test_the_hintless_dump_of_a_second_paste_is_verified_by_its_plain_sum():
    from uidrive.clipboard import _inserted

    before = field_from("api28_after_pasted_once.xml", hints=False)
    after = field_from("api28_after_second.xml", hints=False)
    sent = after.element.text.removeprefix(before.element.text)
    assert len(sent) == 12
    assert _inserted(before.element.text, sent, after.element.text)


def test_the_hintless_dump_of_a_first_paste_is_not_a_plain_sum():
    from uidrive.clipboard import _inserted

    before = field_from("api28_before.xml", hints=False)
    after = field_from("api28_after_pasted_once.xml", hints=False)
    assert before.element.text == "Search…"  # the placeholder shown as text
    assert not _inserted(before.element.text, after.element.text, after.element.text)


def old_android(fake_adb, **field_args) -> FakeAndroid:
    return FakeAndroid(
        fake_adb, SERIAL, form(query(**field_args)), start="main", api=28,
        clipboard=True, transport_id=7,
    )  # fmt: skip


def test_a_hintless_dump_verifies_the_text_added_to_a_known_text(fake_adb):
    android = old_android(fake_adb, text="abc", hint="")
    assert b' hint="' not in android.render_xml()
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == "abc" + JAPANESE


def test_a_hintless_dump_verifies_an_empty_field_with_only_the_pasted_text(fake_adb):
    android = old_android(fake_adb, text="", hint="")
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_a_hintless_dump_never_judges_a_cut_or_a_difference(fake_adb, capsys):
    android = old_android(fake_adb, text="abc", hint="")
    android.paste_limit = 5
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    details = error_of(out)["details"]
    assert (details["reason"], details["why"]) == ("not_verified", "hint_ambiguous")


def test_the_clear_button_that_narrows_the_field_does_not_fail_the_check(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )

    def appear() -> None:
        screen = android._screens["main"]
        narrowed = tuple(
            replace(e, bounds=(10, 100, 240, 160)) if e.cls == EDIT else e
            for e in screen.elements
        )
        button = El(
            (240, 100, 300, 160), desc="Clear text", cls="android.widget.ImageButton"
        )
        android._screens["main"] = replace(screen, elements=(*narrowed, button))

    android.after_paste = appear
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_the_compiled_copies_of_the_jar_are_removed_by_name(device, android):
    android.helper_leaves_oat = True
    android.oat.add("x86_64/other.odex")  # not ours: it must stay
    assert device.paste_text(JAPANESE, package=SHOP).jar_removed is True
    assert android.oat == {"x86_64/other.odex"}


def test_compiled_copies_that_stay_are_reported_as_a_remaining_jar(
    android, fake_adb, capsys
):
    android.helper_leaves_oat = True
    android.oat_rm_denied = True
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0
    assert json.loads(out)["warnings"] == [JAR_NOTE]


def test_the_cleanup_command_names_three_files_and_never_removes_a_tree():
    assert "rm -r" not in CLEANUP
    assert "rm -f -r" not in CLEANUP
    assert "uiprobe-clip.$n" in CLEANUP
    assert "for n in odex vdex art" in CLEANUP
    assert "rmdir" not in CLEANUP  # no folder is removed
    assert '[ -L "$d" ]' in CLEANUP  # links are checked

    assert "|| left=1" in CLEANUP  # a failed unlink counts as present
    assert "dalvik" not in CLEANUP


# --- round nine: narrow bounds, ambiguous hints, safe traversal ---


def element_with(left, top, right, bottom):
    from uiprobe.model import Bounds, Element

    return Element(
        id="e1", parent=None, class_name=EDIT, bounds=Bounds(left, top, right, bottom)
    )


@pytest.mark.parametrize(
    ("new", "ok"),
    [
        ((0, 0, 400, 50), True),  # unchanged
        ((0, 0, 320, 50), True),  # a clear button narrows it (20 %)
        ((0, 0, 300, 50), True),  # 25 %
        ((0, 0, 299, 50), False),  # more than 25 %
        ((0, 0, 520, 50), False),  # it widens by more than 25 %
        ((1, 0, 400, 50), False),  # the left edge moved
        ((0, 1, 400, 50), False),  # the top edge moved
        ((0, 0, 400, 49), False),  # the bottom edge moved
        ((0, 0, 0, 50), False),  # nothing left of it
    ],
)
def test_only_the_right_edge_may_move_and_only_a_little(new, ok):
    from uidrive.clipboard import _bounds_after_ok

    assert _bounds_after_ok(element_with(0, 0, 400, 50), element_with(*new)) is ok


def test_a_matching_editor_with_overlapping_bounds_after_a_tab_switch_is_not_verified(
    fake_adb, capsys
):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        (
            Screen("main", f"{SHOP}/.Main", (field(),)),
            Screen(
                "again",
                f"{SHOP}/.Main",
                (
                    El(
                        (50, 100, 300, 160), text=JAPANESE, hint="Search", rid=FIELD,
                        cls=EDIT, focusable=True, focused=True,
                    ),
                ),
            ),
        ),
        start="main",
        clipboard=True,
        transport_id=7,
    )  # fmt: skip
    android.paste_then_show = "again"  # the paste landed in the other editor
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "not_verified"
    assert error["details"]["why"] == "field_changed"


@pytest.mark.parametrize("sent", ["京", "東京"])
def test_a_paste_handler_that_clears_the_field_and_reveals_the_hint_is_not_verified(
    fake_adb, capsys, sent
):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="東", hint="東京")),
        start="main", clipboard=True, transport_id=7,
    )  # fmt: skip
    android.hint_as_text = True  # an empty field shows its hint as its text
    android.paste_transform = lambda _old, _clip: ""  # the key consumed and cleared
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text=sent))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "not_verified"
    assert error_of(out)["details"]["why"] == "hint_ambiguous"


def test_a_hintless_paste_that_leaves_a_text_the_field_showed_is_not_verified(
    fake_adb, capsys
):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="abc", hint="")), start="main", api=28,
        clipboard=True, transport_id=7,
    )  # fmt: skip
    android.paste_transform = lambda old, _clip: old
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv(text="abc"))
    assert code == 14
    assert error_of(out)["details"]["reason"] == "not_verified"


def test_the_cleanup_leaves_every_folder_and_follows_no_link():
    assert "rmdir" not in CLEANUP
    assert "[ -L /data/local/tmp/oat ]" in CLEANUP
    assert CLEANUP.count("-L ") == 2
    assert "|| left=1" in CLEANUP
    assert "-e " in CLEANUP


def test_an_oat_folder_that_cannot_be_listed_is_reported_as_present(
    android, fake_adb, capsys
):
    android.oat_unlistable = True
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0  # the paste worked and was checked
    assert json.loads(out)["warnings"] == [JAR_NOTE]


def test_an_unlistable_oat_folder_is_part_of_an_error_too(android, fake_adb, capsys):
    android.oat_unlistable = True
    android.paste_limit = 3
    error = failure(capsys, fake_adb)
    assert error["details"]["jar_may_remain"] is True
    assert error["message"].endswith(JAR_NOTE)


def test_the_cleanup_command_checks_that_a_folder_can_be_read_and_searched():
    assert CLEANUP.count("[ ! -r ") == 2  # the oat folder and each abi folder
    assert CLEANUP.count("[ ! -x ") == 2
    assert CLEANUP.count("ls ") == 2  # the listing is checked
    assert ">/dev/null 2>&1" in CLEANUP


def test_links_are_checked_before_they_are_taken_for_folders():
    # -L must come before -d, or a link to a folder would be followed
    oat = CLEANUP.index("[ -L /data/local/tmp/oat ]")
    assert oat < CLEANUP.index("[ -d /data/local/tmp/oat ]")
    entry = CLEANUP.index('[ -L "$d" ]')
    assert entry < CLEANUP.index('[ -d "$d" ]')
    assert "! -L" not in CLEANUP  # no "real folder" test that a link could pass first


def test_a_linked_oat_folder_is_reported_as_present(android, fake_adb, capsys):
    android.oat_linked = True
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 0
    assert json.loads(out)["warnings"] == [JAR_NOTE]


# --- a helper stream that resets is the same as one that ends ---


@pytest.mark.parametrize("fault", ["no_file", "rst", "reset"])
def test_a_helper_that_ends_or_resets_is_the_same_outcome_on_every_host(
    android, fake_adb, capsys, fault
):
    android.helper_fault = fault
    error = failure(capsys, fake_adb)
    assert error["details"]["step"] == "set_clip"
    assert error["details"]["reason"] == "no_answer"
    assert error["details"]["clip_may_hold_text"] is True
    assert not [i for i in android.inputs if i.kind == "key"]
    assert removed(fake_adb)


class _BrokenSocket:
    """A socket whose reads and writes fail like the host system's."""

    def __init__(self, error: OSError) -> None:
        self.error = error

    def gettimeout(self):
        return 1.0

    def settimeout(self, _timeout):
        return None

    def recv(self, _size):
        raise self.error

    def sendall(self, _data):
        raise self.error

    def close(self):
        return None


RESET_ERRORS = [
    ConnectionResetError(10054, "reset"),
    ConnectionAbortedError(10053, "aborted"),
    BrokenPipeError(32, "pipe"),
]


@pytest.mark.parametrize("error", RESET_ERRORS, ids=lambda e: type(e).__name__)
def test_a_stream_that_resets_says_so_when_read_or_written(error):
    from adbwire.adb import STREAM_RESET, ExecStream
    from uiprobe.errors import AdbError

    stream = ExecStream(_BrokenSocket(error), "exec:x", 1.0)  # ty: ignore[invalid-argument-type]
    with pytest.raises(AdbError) as read:
        stream.read_line()
    assert read.value.details["reason"] == STREAM_RESET
    with pytest.raises(AdbError) as write:
        stream.send(b"x")
    assert write.value.details["reason"] == STREAM_RESET


def test_any_other_stream_error_keeps_no_reason():
    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    stream = ExecStream(_BrokenSocket(OSError(5, "I/O error")), "exec:x", 1.0)  # ty: ignore[invalid-argument-type]
    with pytest.raises(AdbError) as read:
        stream.read_line()
    assert "reason" not in read.value.details


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize("error", RESET_ERRORS, ids=lambda e: type(e).__name__)
def test_a_reset_while_waiting_for_ok_is_no_answer_not_an_adb_error(
    fake_adb, capsys, monkeypatch, error
):
    from adbwire.adb import ExecStream
    from uiprobe.errors import AdbError

    def line(self, _until):
        raise AdbError("failed", details=self._broken(error))

    monkeypatch.setattr(ExecStream, "_line", line)
    result = failure(capsys, fake_adb)
    assert result["details"]["reason"] == "no_answer"
    assert result["details"]["step"] == "set_clip"
    assert removed(fake_adb)


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize("error", RESET_ERRORS, ids=lambda e: type(e).__name__)
def test_a_reset_while_sending_the_text_is_no_answer_too(
    fake_adb, capsys, monkeypatch, error
):
    from adbwire.adb import ExecStream

    real = ExecStream.send

    def send(self, data):
        if data.endswith(b"\n"):  # the text, not the clearing byte
            self._sock.close()
            self._sock = _BrokenSocket(error)
        return real(self, data)

    monkeypatch.setattr(ExecStream, "send", send)
    result = failure(capsys, fake_adb)
    assert result["details"]["reason"] == "no_answer"
    assert result["details"]["step"] == "set_clip"
    assert removed(fake_adb)


@pytest.mark.usefixtures("android")
def test_an_adb_failure_elsewhere_is_still_an_adb_error(fake_adb, capsys, monkeypatch):
    from adbwire.adb import AdbClient
    from uiprobe.errors import AdbError

    def open_exec(*_args, **_kwargs):
        raise AdbError("refused", details={"request": "exec:x"})

    monkeypatch.setattr(AdbClient, "open_exec", open_exec)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    assert error_of(out)["details"]["step"] == "set_clip"


# --- the crawl never pastes ---


def test_the_crawl_code_does_not_know_the_clipboard_route():
    from pathlib import Path

    import uicrawl

    root = Path(uicrawl.__file__).parent
    crawl_files = [
        *root.glob("crawl*.py"),
        *(root / "crawl").rglob("*.py"),
        *(root / "crawl_driver").rglob("*.py"),
        *(root / "guards").rglob("*.py"),
    ]
    assert len(crawl_files) > 10
    for path in crawl_files:
        text = path.read_text(encoding="utf-8")
        assert "paste_text" not in text, path
        assert "clipjar" not in text, path
        assert "ClipHelper" not in text, path


def test_a_strict_device_without_the_clipboard_refuses_the_route(fake_adb, capsys):
    android = FakeAndroid(fake_adb, SERIAL, form(query()), start="main", transport_id=7)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    assert error_of(out)["details"]["step"] == "push"
    assert fake_adb.unexpected == [f"sync: (for {SERIAL})", f"shell:{CLEANUP}"]
    assert android.helper_starts == 0
    assert android.inputs == []
    fake_adb.unexpected.clear()  # these two refusals are the point of the test


def test_every_error_of_the_route_is_a_uiprobe_error_without_the_text(
    android, fake_adb
):
    android.paste_limit = 1
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert JAPANESE not in json.dumps(
        _error_object(caught.value.code, caught.value.message, caught.value.details),
        ensure_ascii=False,
    )
    assert JAPANESE not in str(caught.value)


def test_the_help_says_plainly_that_the_clipboard_is_lost(capsys):
    assert cli.run(["type", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "WHAT WAS ON THE CLIPBOARD IS LOST" in help_text
    assert "--via {clipboard}" in help_text
    assert "--package PACKAGE" in help_text
    assert "--text-stdin" in help_text
    assert "process list and shell history" in help_text
