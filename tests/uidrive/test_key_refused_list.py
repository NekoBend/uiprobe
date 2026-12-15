"""`RefusedKeys` and how `Device.key` uses it: which keys are refused, and why.

A refused key never reaches the device: every refusal is checked to have sent
nothing, and every allowed key to have sent exactly one command.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.fake_device import El, FakeAndroid, Screen
from uidrive import Device
from uidrive.keys import DEVICE_WIDE_KEY_PREFIXES, DEVICE_WIDE_KEYS, RefusedKeys

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

SERIAL = "emulator-5554"

SCREEN = Screen("main", "com.example.shop/.Main", (El((0, 0, 100, 100), text="Hello"),))

# Typed out, so that a key lost from the fixed ones in the code fails a test.
FIXED = (
    "KEYCODE_AVR_POWER",
    "KEYCODE_CALL",
    "KEYCODE_ENDCALL",
    "KEYCODE_HEADSETHOOK",
    "KEYCODE_LOCK",
    "KEYCODE_POWER",
    "KEYCODE_SLEEP",
    "KEYCODE_SOFT_SLEEP",
    "KEYCODE_STB_POWER",
    "KEYCODE_TV_POWER",
)

NOTHING = RefusedKeys(frozenset(), ())


@pytest.fixture
def device(fake_adb: FakeAdbServer) -> Device:
    FakeAndroid(fake_adb, SERIAL, (SCREEN,), start="main")
    return Device(adb_server=fake_adb.address)


def refusal(
    device: Device, fake_adb: FakeAdbServer, name: str, refused: RefusedKeys | None
) -> str:
    """Press `name`, which must be refused unsent; return the message."""
    before = list(fake_adb.requests)
    with pytest.raises(ValueError, match=r".") as info:
        device.key(name, refused=refused)
    assert fake_adb.requests == before
    assert fake_adb.commands == []
    return str(info.value)


def key_command(code: str) -> tuple[str, str, str]:
    """Return the one command that presses `code`, as the adb server records it."""
    return (SERIAL, "shell", f"input keyevent {code}; echo uiprobe-exit:$?")


def whole_device(code: str) -> str:
    return (
        f"{code} acts on the whole device, not on the app in front; "
        "uidrive does not send it"
    )


class Disguised(str):
    """A str that lies about its content to every method the checks could use."""

    __slots__ = ()

    def __hash__(self) -> int:
        return 0

    def __eq__(self, other: object) -> bool:
        return False

    def __str__(self) -> str:
        return "KEYCODE_BACK"

    def __repr__(self) -> str:
        return "'KEYCODE_BACK'"

    def __format__(self, spec: str) -> str:
        return "KEYCODE_BACK"

    def startswith(self, *_args: object) -> bool:
        return False

    def lower(self) -> str:
        return "back"


# -- making a RefusedKeys -----------------------------------------------------------


def test_the_properties_give_what_was_passed() -> None:
    refused = RefusedKeys(
        frozenset({"KEYCODE_F1", "KEYCODE_F2"}), ("KEYCODE_TV_", "KEYCODE_A"), "my_file"
    )
    assert refused.keys == frozenset({"KEYCODE_F1", "KEYCODE_F2"})
    assert refused.prefixes == ("KEYCODE_TV_", "KEYCODE_A")
    assert refused.source == "my_file"


def test_the_source_has_a_neutral_default() -> None:
    assert NOTHING.source == "the refused-keys list"


@pytest.mark.parametrize("name", ["keys", "prefixes", "source", "extra"])
def test_the_attributes_cannot_be_set(name: str) -> None:
    refused = RefusedKeys(frozenset({"KEYCODE_F1"}), ())
    with pytest.raises(AttributeError):
        setattr(refused, name, frozenset())
    assert refused == RefusedKeys(frozenset({"KEYCODE_F1"}), ())


def test_emptying_the_collections_it_was_made_from_changes_nothing() -> None:
    keys = {"KEYCODE_F1"}
    prefixes = ["KEYCODE_TV_"]
    refused = RefusedKeys(keys, prefixes)  # ty: ignore[invalid-argument-type]
    keys.clear()
    prefixes.clear()
    assert refused.keys == frozenset({"KEYCODE_F1"})
    assert refused.prefixes == ("KEYCODE_TV_",)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "KEYCODE_",
        "keycode_f1",
        "KEYCODE_f1",
        "F1",
        "power",
        " KEYCODE_F1",
        "KEYCODE_F1\n",
        "KEYCODE_" + "A" * 41,
        "KEYCODE_\N{ARABIC-INDIC DIGIT ONE}",
    ],
)
def test_a_bad_name_is_refused_as_a_key_and_as_a_prefix(bad: str) -> None:
    message = f"not a key name or prefix: {bad!r}"
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys(frozenset({bad}), ())
    assert str(info.value) == message
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys(frozenset(), ("KEYCODE_TV_", bad))
    assert str(info.value) == message


def test_the_longest_name_is_accepted() -> None:
    longest = "KEYCODE_" + "A" * 40
    refused = RefusedKeys(frozenset({longest}), (longest,))
    assert (refused.keys, refused.prefixes) == (frozenset({longest}), (longest,))


def test_a_long_bad_name_is_cut_in_the_message() -> None:
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys(frozenset({"KEYCODE_" + "A" * 1000}), ())
    assert str(info.value) == f"not a key name or prefix: 'KEYCODE_{'A' * 52}'"


def test_one_bare_string_is_not_taken_for_a_list_of_names() -> None:
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys("KEYCODE_F1", ())  # ty: ignore[invalid-argument-type]
    assert str(info.value) == "not a key name or prefix: 'K'"
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys(frozenset(), "KEYCODE_F1")  # ty: ignore[invalid-argument-type]
    assert str(info.value) == "not a key name or prefix: 'K'"


@pytest.mark.parametrize(
    ("bad", "kind"), [(4, "int"), (None, "NoneType"), (b"KEYCODE_F1", "bytes")]
)
def test_a_name_or_source_that_is_no_str_is_refused(bad, kind: str) -> None:
    message = f"a key name must be a str, not {kind}"
    with pytest.raises(TypeError) as info:
        RefusedKeys(frozenset({bad}), ())
    assert str(info.value) == message
    with pytest.raises(TypeError) as info:
        RefusedKeys(frozenset(), (bad,))
    assert str(info.value) == message
    with pytest.raises(TypeError) as info:
        RefusedKeys(frozenset(), (), bad)
    assert str(info.value) == f"source must be a str, not {kind}"


def test_str_subclasses_are_stored_as_plain_str() -> None:
    refused = RefusedKeys(
        frozenset({Disguised("KEYCODE_F1")}),
        (Disguised("KEYCODE_TV_"),),
        Disguised("my_file"),
    )
    (key,) = refused.keys
    (prefix,) = refused.prefixes
    assert [type(part) for part in (key, prefix, refused.source)] == [str, str, str]
    assert (key, prefix, refused.source) == ("KEYCODE_F1", "KEYCODE_TV_", "my_file")


def test_a_str_subclass_is_checked_by_its_real_content() -> None:
    with pytest.raises(ValueError, match="not a key name") as info:
        RefusedKeys(frozenset({Disguised("power")}), ())
    assert str(info.value) == "not a key name or prefix: 'power'"


# -- comparing and showing ----------------------------------------------------------


def test_equal_lists_are_equal_and_hash_alike() -> None:
    first = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",), "my_file")
    second = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",), "my_file")
    assert first == second
    assert hash(first) == hash(second)
    assert len({first, second}) == 1


@pytest.mark.parametrize(
    "other",
    [
        RefusedKeys(frozenset({"KEYCODE_F2"}), ("KEYCODE_TV_", "KEYCODE_A"), "my_file"),
        RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",), "my_file"),
        RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_A", "KEYCODE_TV_"), "my_file"),
        RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_", "KEYCODE_A"), "other"),
    ],
    ids=["keys", "prefixes", "prefix-order", "source"],
)
def test_any_difference_makes_them_unequal(other: RefusedKeys) -> None:
    refused = RefusedKeys(
        frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_", "KEYCODE_A"), "my_file"
    )
    assert refused != other
    assert len({refused, other}) == 2


def test_it_is_not_equal_to_the_parts_it_is_made_of() -> None:
    parts = (frozenset(), (), "the refused-keys list")
    assert RefusedKeys(*parts) != parts
    assert NOTHING.__eq__(parts) is NotImplemented


def test_the_repr_shows_every_part() -> None:
    refused = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",), "my_file")
    assert repr(refused) == (
        "RefusedKeys(keys=frozenset({'KEYCODE_F1'}), prefixes=('KEYCODE_TV_',),"
        " source='my_file')"
    )


# -- refused by the list ------------------------------------------------------------


@pytest.mark.parametrize("source", [None, "my_file"])
def test_a_key_refused_by_name(device, fake_adb, source: str | None) -> None:
    keys = frozenset({"KEYCODE_F1"})
    refused = RefusedKeys(keys, ()) if source is None else RefusedKeys(keys, (), source)
    shown = source or "the refused-keys list"
    assert refusal(device, fake_adb, "KEYCODE_F1", refused) == (
        f"KEYCODE_F1 is refused by {shown}; remove it there to send it"
    )


@pytest.mark.parametrize("source", [None, "my_file"])
@pytest.mark.parametrize("name", ["KEYCODE_F1", "KEYCODE_F12", "KEYCODE_F"])
def test_a_key_refused_by_a_prefix(
    device, fake_adb, name: str, source: str | None
) -> None:
    prefixes = ("KEYCODE_TV_", "KEYCODE_F")
    refused = (
        RefusedKeys(frozenset(), prefixes)
        if source is None
        else RefusedKeys(frozenset(), prefixes, source)
    )
    shown = source or "the refused-keys list"
    assert refusal(device, fake_adb, name, refused) == (
        f"{name} is refused because {shown} lists the prefix KEYCODE_F;"
        " changing that prefix affects every key that starts with it"
    )


def test_a_key_refused_by_a_prefix_and_by_name(device, fake_adb) -> None:
    refused = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_F",), "my_file")
    assert refusal(device, fake_adb, "KEYCODE_F1", refused) == (
        "KEYCODE_F1 is refused because my_file lists the prefix KEYCODE_F;"
        " changing that prefix affects every key that starts with it;"
        " KEYCODE_F1 is also listed by name"
    )


@pytest.mark.parametrize(
    "prefixes",
    [("KEYCODE_F", "KEYCODE_FORWARD"), ("KEYCODE_FORWARD", "KEYCODE_F")],
)
def test_the_first_prefix_that_matches_is_named(
    device, fake_adb, prefixes: tuple[str, ...]
) -> None:
    refused = RefusedKeys(frozenset(), prefixes)
    assert refusal(device, fake_adb, "KEYCODE_FORWARD", refused) == (
        "KEYCODE_FORWARD is refused because the refused-keys list lists the prefix"
        f" {prefixes[0]}; changing that prefix affects every key that starts with it"
    )


@pytest.mark.parametrize("name", ["back", "BACK", "Back", "KEYCODE_BACK"])
def test_an_alias_is_refused_by_the_key_it_stands_for(
    device, fake_adb, name: str
) -> None:
    by_name = RefusedKeys(frozenset({"KEYCODE_BACK"}), ())
    assert refusal(device, fake_adb, name, by_name) == (
        "KEYCODE_BACK is refused by the refused-keys list; remove it there to send it"
    )
    by_prefix = RefusedKeys(frozenset(), ("KEYCODE_BAC",))
    assert refusal(device, fake_adb, name, by_prefix) == (
        "KEYCODE_BACK is refused because the refused-keys list lists the prefix"
        " KEYCODE_BAC; changing that prefix affects every key that starts with it"
    )


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (
            "KEYCODE_F1",
            "KEYCODE_F1 is refused by the refused-keys list; remove it there to"
            " send it",
        ),
        (
            "KEYCODE_TV_INPUT",
            "KEYCODE_TV_INPUT is refused because the refused-keys list lists the"
            " prefix KEYCODE_TV_; changing that prefix affects every key that starts"
            " with it",
        ),
        ("KEYCODE_POWER", whole_device("KEYCODE_POWER")),
    ],
    ids=["by-name", "by-prefix", "fixed"],
)
def test_a_str_subclass_cannot_slip_past_the_list(
    device, fake_adb, name: str, message: str
) -> None:
    refused = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",))
    assert refusal(device, fake_adb, Disguised(name), refused) == message


def test_a_list_made_of_str_subclasses_still_refuses(device, fake_adb) -> None:
    refused = RefusedKeys(
        frozenset({Disguised("KEYCODE_F1")}),
        (Disguised("KEYCODE_TV_"),),
        Disguised("my_file"),
    )
    assert refusal(device, fake_adb, "KEYCODE_F1", refused) == (
        "KEYCODE_F1 is refused by my_file; remove it there to send it"
    )
    assert refusal(device, fake_adb, "KEYCODE_TV_INPUT", refused) == (
        "KEYCODE_TV_INPUT is refused because my_file lists the prefix KEYCODE_TV_;"
        " changing that prefix affects every key that starts with it"
    )


# -- the fixed keys -----------------------------------------------------------------


@pytest.mark.parametrize("name", FIXED)
def test_a_fixed_key_is_refused_whatever_the_list_holds(
    device, fake_adb, name: str
) -> None:
    for refused in (
        None,
        NOTHING,
        RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_MEDIA_",), "my_file"),
        RefusedKeys(frozenset({name}), (), "my_file"),
        # The message stays the same: the list is not what refuses it.
        RefusedKeys(frozenset({name}), (name, "KEYCODE_A"), "my_file"),
    ):
        assert refusal(device, fake_adb, name, refused) == whole_device(name)


# -- the built-in lists -------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["KEYCODE_VOLUME_UP", "KEYCODE_MEDIA_PLAY", "KEYCODE_STEM_1"]
)
def test_without_a_list_the_built_in_ones_are_used(device, fake_adb, name: str) -> None:
    assert refusal(device, fake_adb, name, None) == whole_device(name)
    before = list(fake_adb.requests)
    with pytest.raises(ValueError, match="whole device") as info:
        device.key(name)
    assert str(info.value) == whole_device(name)
    assert fake_adb.requests == before


def test_the_built_in_lists_given_as_a_list_are_named_as_one(device, fake_adb) -> None:
    refused = RefusedKeys(DEVICE_WIDE_KEYS, DEVICE_WIDE_KEY_PREFIXES)
    assert refusal(device, fake_adb, "KEYCODE_VOLUME_UP", refused) == (
        "KEYCODE_VOLUME_UP is refused by the refused-keys list; remove it there to"
        " send it"
    )


# -- allowed keys -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("KEYCODE_F10", "KEYCODE_F10"),  # F1 is listed by name only
        ("KEYCODE_TV", "KEYCODE_TV"),  # shorter than the prefix KEYCODE_TV_
        ("KEYCODE_VOLUME_UP", "KEYCODE_VOLUME_UP"),  # only the built-in list has it
        ("KEYCODE_MEDIA_PLAY", "KEYCODE_MEDIA_PLAY"),  # the same, by a prefix
        ("back", "KEYCODE_BACK"),
    ],
)
def test_a_key_the_list_does_not_hold_is_sent_once(
    device, fake_adb, name: str, code: str
) -> None:
    refused = RefusedKeys(frozenset({"KEYCODE_F1"}), ("KEYCODE_TV_",))
    assert device.key(name, refused=refused) == code
    assert fake_adb.commands == [key_command(code)]


def test_one_press_with_a_list_does_not_change_the_next_without(
    device, fake_adb
) -> None:
    assert device.key("KEYCODE_VOLUME_UP", refused=NOTHING) == "KEYCODE_VOLUME_UP"
    before = list(fake_adb.requests)
    with pytest.raises(ValueError, match="whole device"):
        device.key("KEYCODE_VOLUME_UP")
    assert fake_adb.requests == before
    assert fake_adb.commands == [key_command("KEYCODE_VOLUME_UP")]


# -- names that are no keys, and a wrong list ---------------------------------------


@pytest.mark.parametrize("name", ["power", "keycode_power", "KEYCODE_Power"])
def test_an_empty_list_does_not_admit_an_unknown_name(
    device, fake_adb, name: str
) -> None:
    assert refusal(device, fake_adb, name, NOTHING) == (
        f"unknown key {name!r}: use one of back, home, enter, delete, forward_delete,"
        " tab, escape, menu, search, recents, up, down, left, right, center, page_up,"
        " page_down, space or a KEYCODE_ name in upper case"
    )


def test_an_empty_list_does_not_admit_a_number(device, fake_adb) -> None:
    assert refusal(device, fake_adb, "26", NOTHING) == (
        "key numbers are not accepted because input keyevent can read them as digits;"
        " use a KEYCODE_ name such as KEYCODE_BACK"
    )
    assert refusal(device, fake_adb, "KEYCODE_26", NOTHING) == (
        "KEYCODE_26 is not a key name, and input keyevent may read the digits as a"
        " key code; use the real name such as KEYCODE_BACK"
    )


@pytest.mark.parametrize(("name", "kind"), [(26, "int"), (None, "NoneType")])
def test_a_name_that_is_no_str_is_refused(device, fake_adb, name, kind: str) -> None:
    before = list(fake_adb.requests)
    with pytest.raises(TypeError) as info:
        device.key(name, refused=NOTHING)
    assert str(info.value) == f"a key name must be a str, not {kind}"
    assert fake_adb.requests == before


@pytest.mark.parametrize(
    ("refused", "kind"),
    [
        ((), "tuple"),
        (("KEYCODE_F1",), "tuple"),
        (frozenset({"KEYCODE_F1"}), "frozenset"),
        ("", "str"),
        (False, "bool"),
        (RefusedKeys, "type"),
    ],
)
def test_a_list_of_another_type_is_refused(device, fake_adb, refused, kind) -> None:
    before = list(fake_adb.requests)
    with pytest.raises(TypeError) as info:
        device.key("back", refused=refused)
    assert str(info.value) == f"refused must be a RefusedKeys or None, not {kind}"
    assert fake_adb.requests == before
    assert fake_adb.commands == []
