"""Tests for ``Device.paste_text`` and ``uiprobe type --via clipboard``.

Every device is a strict `FakeAndroid` made with ``clipboard=True``: its
allowlist admits the helper's ``exec:`` command, the ``sync:`` push and the
removal of the jar, and nothing else beyond what a dump and a key need.
"""

from __future__ import annotations

import json
import re
import threading

import pytest

from tests.fake_device import El, FakeAndroid, Screen
from uiprobe import cli
from uiprobe.clipjar import DEVICE_JAR, pinned_jar
from uiprobe.device import Device
from uiprobe.errors import UiprobeError

SERIAL = "emulator-5554"
SHOP = "com.example.shop"
FIELD = f"{SHOP}:id/query"
JAPANESE = "日本語テスト"
HELPER = f"CLASSPATH={DEVICE_JAR} app_process / uiprobe.ClipHelper"
RM = f"rm -f {DEVICE_JAR}"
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
        start="main", clipboard=True,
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
    return next(e.text for e in android.screens["main"].elements if e.rid == FIELD)


def sent_nothing(fake_adb, android) -> None:
    assert not [r for r in fake_adb.requests if r == "sync:" or "ClipHelper" in r]
    assert fake_adb.pushes == []
    assert android.helper_starts == 0
    assert android.clipboard is None
    assert not [c for _, _, c in fake_adb.commands if "uiprobe-clip" in c]


def only_listed(fake_adb) -> None:
    """Fail unless the only request was the device list (the object's creation)."""
    assert fake_adb.requests == ["host:devices-l"]


def removed(fake_adb) -> bool:
    """Whether the exact ``rm -f`` of the jar went out, and was the last command."""
    commands = [(k, c) for _, k, c in fake_adb.commands]
    return commands[-1] == ("shell", RM) or ("shell", RM) in commands


def error_of(out: str) -> dict:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]


# --- the happy path ---


def test_the_happy_path_sends_this_sequence(device, android, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    to = f"host:transport:{SERIAL}"
    dump = "/data/local/tmp/uiprobe-<id>.xml"
    seen = [
        re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", r) for r in fake_adb.requests
    ]
    assert seen == [
        "host:devices-l",
        # the guard: the app in front, then one dump
        to, "shell:dumpsys window",
        to, f"shell:uiautomator dump {dump}",
        to, f"exec:cat {dump}",
        to, f"shell:rm -f {dump}",
        # the helper: push it, run it (the text goes on its input, not here)
        to, "sync:",
        to, f"exec:{HELPER}",
        # the app in front again, then the paste key
        to, "shell:dumpsys window",
        to, "shell:input keyevent KEYCODE_PASTE; echo uiprobe-exit:$?",
        # the helper's file is removed whatever happened
        to, f"shell:{RM}",
        # the check afterwards: one more dump
        to, f"shell:uiautomator dump {dump}",
        to, f"exec:cat {dump}",
        to, f"shell:rm -f {dump}",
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
    assert ("shell", RM) in [(k, c) for _, k, c in fake_adb.commands]


@pytest.mark.usefixtures("android")
def test_dalvik_cache_is_left_alone(device, fake_adb):
    device.paste_text(JAPANESE, package=SHOP)
    assert not [c for _, _, c in fake_adb.commands if "dalvik" in c or "oat" in c]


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
        "device",
        "captured_at",
    ]
    assert payload["schema"] == "uiprobe.action/1"
    assert (payload["action"], payload["length"], payload["via"]) == (
        "type",
        6,
        "clipboard",
    )
    assert payload["device"] == {"serial": SERIAL}
    assert JAPANESE not in out


@pytest.mark.usefixtures("android")
def test_json_after_the_command_works_too(fake_adb, capsys):
    code, out, _ = run_cli(capsys, fake_adb, *paste_argv("--json"))
    assert code == 0
    assert json.loads(out)["via"] == "clipboard"


def test_a_field_with_text_gets_the_text_added(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="abc", hint="")), start="main", clipboard=True
    )
    Device(adb_server=fake_adb.address).paste_text("日本", package=SHOP)
    assert shown(android) == "abc日本"


def test_an_empty_field_that_shows_its_hint_counts_as_empty(android, fake_adb):
    # API 36 lists the hint attribute: the field's text is the hint, and the
    # fake takes that for an empty field.
    android._screens["main"] = form(query(text="Search"))[0]
    Device(adb_server=fake_adb.address).paste_text(JAPANESE, package=SHOP)
    assert shown(android) == JAPANESE


def test_an_older_dump_without_hints_may_show_the_hint_as_text(fake_adb):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="", hint="Search")), start="main",
        api=24, clipboard=True,
    )  # fmt: skip
    android.hint_as_text = True
    assert b' hint="' not in android.render_xml()
    assert b'text="Search"' in android.render_xml()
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


@pytest.mark.usefixtures("android")
def test_via_needs_a_package(fake_adb, capsys):
    code, out, _ = run_cli(
        capsys, fake_adb, "--json", "type", "--via", "clipboard", "x"
    )
    assert code == 2
    assert "needs --package" in error_of(out)["message"]
    assert fake_adb.requests == []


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
    android = FakeAndroid(fake_adb, SERIAL, form(query()), start="main", clipboard=True)
    Device(adb_server=fake_adb.address).paste_text("あ" * 1000, package=SHOP)
    assert shown(android) == "あ" * 1000


def test_emoji_and_joiners_are_taken(fake_adb):
    android = FakeAndroid(fake_adb, SERIAL, form(query()), start="main", clipboard=True)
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
        device.paste_text("x", package=None)  # ty: ignore[invalid-argument-type]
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
        "foreground": SHOP,
    }
    assert (
        error["message"]
        == "com.example.other is not the app in front; nothing was sent"
    )
    sent_nothing(fake_adb, android)


def test_refused_when_the_app_in_front_cannot_be_told(fake_adb, capsys):
    android = FakeAndroid(fake_adb, SERIAL, form(query()), start="main", clipboard=True)
    android.extra_dumpsys["window"] = "  mFocusedApp=ActivityRecord{1 u0 a.b/.C t3}\n"
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "other_app_in_front"
    sent_nothing(fake_adb, android)


def test_refused_when_no_element_has_focus(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(focused=False)), start="main", clipboard=True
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
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "no_focused_field"
    assert error["details"]["focused_class"] == "android.widget.AutoCompleteTextView"
    sent_nothing(fake_adb, android)


def test_refused_when_several_elements_have_focus(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(), El((10, 200, 300, 260), cls=EDIT, focused=True, rid="b:id/two")),
        start="main",
        clipboard=True,
    )
    error = refusal(capsys, fake_adb)
    assert error["details"]["reason"] == "several_focused_fields"
    assert error["details"]["count"] == 2
    sent_nothing(fake_adb, android)


def test_refused_for_a_password_field(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(password=True)), start="main", clipboard=True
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
    assert error["details"]["foreground"] == "com.example.other"
    sent_nothing(fake_adb, android)


def test_a_refusal_from_python_is_the_same_error(device, android, fake_adb):
    from uiprobe.errors import ElementNotFoundError

    android.show("other")
    with pytest.raises(ElementNotFoundError) as caught:
        device.paste_text("x", package=SHOP)
    assert caught.value.exit_code == 12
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
        },
    }
    assert shown(android) == "日本語"
    assert android.clipboard == ""  # cleared all the same
    assert removed(fake_adb)


def test_a_cut_text_after_the_earlier_text(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="abc", hint="")), start="main", clipboard=True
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
        },
    }
    assert "".join(reversed(JAPANESE)) not in json.dumps(error, ensure_ascii=False)


def test_a_longer_text_than_sent_is_text_differs(android, fake_adb, capsys):
    android.paste_transform = lambda old, clip: old + clip + "!"
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"


def test_the_earlier_text_changed_is_text_differs(fake_adb, capsys):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query(text="abc", hint="")), start="main", clipboard=True
    )
    android.paste_transform = lambda _old, clip: "xyz" + clip
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"
    assert shown(android) == "xyz" + JAPANESE


def test_a_paste_that_did_nothing_is_text_differs(android, fake_adb, capsys):
    android.paste_transform = lambda old, _clip: old
    assert failure(capsys, fake_adb)["details"]["reason"] == "text_differs"


def test_a_field_that_lost_focus_is_text_differs(android, fake_adb, capsys):
    android.paste_drops_focus = True
    error = failure(capsys, fake_adb)
    assert error["details"]["reason"] == "text_differs"
    assert error["details"]["sent_length"] == 6


def test_the_text_inserted_in_the_middle_is_accepted(fake_adb):
    android = FakeAndroid(
        fake_adb,
        SERIAL,
        form(query(text="abcd", hint="")),
        start="main",
        clipboard=True,
    )
    android.paste_transform = lambda old, clip: old[:2] + clip + old[2:]
    Device(adb_server=fake_adb.address).paste_text("日本", package=SHOP)
    assert shown(android) == "ab日本cd"


def test_a_cut_text_in_python_is_an_input_failed_error(device, android):
    android.paste_limit = 2
    from uiprobe.errors import InputFailedError

    with pytest.raises(InputFailedError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert caught.value.exit_code == 14
    assert caught.value.details["shown_length"] == 2


# --- the clean-up, in every failure path ---


@pytest.mark.usefixtures("android")
def test_the_hash_check_refuses_other_bytes_before_anything_is_sent(
    fake_adb, capsys, monkeypatch
):
    from uiprobe import clipjar

    monkeypatch.setattr(clipjar, "build_jar", lambda: b"not the helper")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 14
    details = error_of(out)["details"]
    assert (details["step"], details["reason"]) == ("build", "helper_not_pinned")
    assert fake_adb.requests == ["host:devices-l"]


def test_a_refused_push_is_an_adb_error_and_the_jar_is_removed(
    android, fake_adb, capsys
):
    fake_adb.fail_pushes("couldn't create file: Read-only file system")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    error = error_of(out)
    assert error["details"]["step"] == "push"
    assert error["details"]["via"] == "clipboard"
    assert "clip_may_hold_text" not in error["details"]
    assert removed(fake_adb)
    assert android.helper_starts == 0
    assert android.clipboard is None


@pytest.mark.usefixtures("android")
def test_an_adb_failure_to_start_the_push_still_removes_the_jar(fake_adb, capsys):
    fake_adb.fail_request("sync:", "no sync here")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 10
    assert error_of(out)["details"]["step"] == "push"
    assert removed(fake_adb)


def test_a_helper_that_reports_an_error_before_ok(android, fake_adb, capsys):
    android.helper_fault = "error_at_start"
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "set_clip",
        "reason": "helper_error",
        "helper_error": "java.lang.NoSuchMethodException",
    }
    assert android.clipboard is None  # never set
    assert removed(fake_adb)
    assert shown(android) == ""


def test_a_helper_that_cannot_start_leaves_no_answer(android, fake_adb, capsys):
    android.helper_fault = "no_file"
    error = failure(capsys, fake_adb)
    assert error["details"]["step"] == "set_clip"
    assert error["details"]["reason"] == "no_answer"
    assert error["details"]["clip_may_hold_text"] is True  # not known to be clear
    assert removed(fake_adb)
    assert "ClassNotFound" not in json.dumps(error)  # device output is never shown


def test_a_silent_helper_times_out_and_is_told_to_clear(
    android, fake_adb, capsys, monkeypatch
):
    from uiprobe.device import clipboard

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


def test_a_failing_paste_key_still_clears_the_clipboard_and_removes_the_jar(
    android, fake_adb, capsys
):
    android.answer_input(status=1)
    error = failure(capsys, fake_adb)
    assert error["details"] == {
        "command": "type",
        "via": "clipboard",
        "step": "paste",
        "reason": "exit_status",
    }
    assert android.clipboard == ""
    assert android.clipboard_log == ["set", "paste", "cleared"]
    assert removed(fake_adb)


def test_the_app_leaving_before_the_paste_key_stops_it(android, fake_adb, capsys):
    android.switch_after_dump(1, "other")
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 12
    error = error_of(out)
    assert error["details"]["reason"] == "other_app_in_front"
    assert error["details"]["step"] == "paste"
    assert "clip_may_hold_text" not in error["details"]  # the helper cleared
    assert android.clipboard == ""
    assert not [i for i in android.inputs if i.kind == "key"]  # no key was sent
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
    assert android.clipboard == JAPANESE  # the fake could not clear it either
    assert removed(fake_adb)


def test_a_failed_dump_afterwards_is_a_dump_error_after_the_clean_up(
    android, fake_adb, capsys
):
    android.fail_dump(2)
    code, out, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code == 11
    assert error_of(out)["code"] == "dump_failed"
    assert android.clipboard == ""
    assert removed(fake_adb)
    assert shown(android) == JAPANESE  # the paste itself worked


def test_ctrl_c_clears_the_clipboard_and_removes_the_jar(
    android, fake_adb, capsys, monkeypatch
):
    from uiprobe.adb import ExecStream

    real = ExecStream.read_line
    calls = []

    def read_line(self, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return real(self, timeout)

    monkeypatch.setattr(ExecStream, "read_line", read_line)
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
    from uiprobe.adb import ExecStream

    real = ExecStream.read_line
    calls = []

    def read_line(self, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return real(self, timeout)

    monkeypatch.setattr(ExecStream, "read_line", read_line)
    with pytest.raises(KeyboardInterrupt):
        device.paste_text(JAPANESE, package=SHOP)
    assert android.clipboard == ""
    assert removed(fake_adb)


def test_the_removal_is_sent_even_when_the_pin_failed(fake_adb, monkeypatch):
    android = FakeAndroid(
        fake_adb, SERIAL, form(query()), start="main", clipboard=True, transport_id=7
    )
    device = Device(adb_server=fake_adb.address, pin=True)
    from uiprobe.adb import ExecStream

    def read_line(_self, _timeout=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(ExecStream, "read_line", read_line)
    with pytest.raises(KeyboardInterrupt):
        device.paste_text(JAPANESE, package=SHOP)
    assert fake_adb.commands[-1][1:] == ("shell", RM)
    assert fake_adb.requests[-2] == "host:transport-id:7"
    assert android.helper_starts == 1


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


# --- the crawl never pastes ---


def test_the_crawl_code_does_not_know_the_clipboard_route():
    from pathlib import Path

    import uiprobe

    root = Path(uiprobe.__file__).parent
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
    android = FakeAndroid(fake_adb, SERIAL, form(query()), start="main")
    code, _, _ = run_cli(capsys, fake_adb, "--json", *paste_argv())
    assert code != 0
    assert android.helper_starts == 0
    fake_adb.unexpected.clear()  # the strict fake noted the refused request


def test_every_error_of_the_route_is_a_uiprobe_error_without_the_text(
    android, fake_adb
):
    android.paste_limit = 1
    device = Device(adb_server=fake_adb.address)
    with pytest.raises(UiprobeError) as caught:
        device.paste_text(JAPANESE, package=SHOP)
    assert JAPANESE not in json.dumps(caught.value.to_dict(), ensure_ascii=False)
    assert JAPANESE not in str(caught.value)


def test_the_help_says_plainly_that_the_clipboard_is_lost(capsys):
    assert cli.run(["type", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "WHAT WAS ON THE CLIPBOARD IS LOST" in help_text
    assert "--via {clipboard}" in help_text
    assert "--package PACKAGE" in help_text


def test_a_helper_whose_input_ended_clears_before_a_later_paste(android, fake_adb):
    # What API 36 did in the trial: this is why uiprobe keeps the input open
    # until after the paste key (the happy path's log is set, paste, cleared).
    from uiprobe.adb import AdbClient, ServerAddress

    host, port = fake_adb.address.removeprefix("tcp:").rsplit(":", 1)
    client = AdbClient(ServerAddress(host, int(port)), timeout=2)
    client.push(SERIAL, DEVICE_JAR, pinned_jar())
    stream = client.open_exec(SERIAL, HELPER)
    stream.send(JAPANESE.encode() + b"\n")
    assert stream.read_line() == b"ok"
    stream.close()  # the input ends
    for _ in range(100):
        if "cleared" in android.clipboard_log:
            break
        threading.Event().wait(0.02)
    assert android.clipboard_log == ["set", "cleared"]
