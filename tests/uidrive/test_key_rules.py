"""`uidrive.keyrules`: what the ``[keys]`` table of a settings file refuses.

`read_key_rules` gives the refused keys and prefixes, with the fixed keys
(power, sleep and calls) always among them. The expected lists are typed out
here, so a key that gets lost on the way to the result fails a test.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from uidrive import keyrules
from uidrive.keyrules import (
    KeyRules,
    key_identity,
    read_key_rules,
    removal_warnings,
    with_fixed_keys,
)
from uidrive.keys import FIXED_DEVICE_KEYS
from uidrive.settingsfile import SettingsError

FILE = "uiprobe.toml"

# The keys no settings file can allow, in the order the result adds them.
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

# The other keys that are refused unless a settings file says otherwise.
LISTED = (
    "KEYCODE_ACCESSIBILITY",
    "KEYCODE_ALL_APPS",
    "KEYCODE_ASSIST",
    "KEYCODE_AVR_INPUT",
    "KEYCODE_BOOKMARK",
    "KEYCODE_BRIGHTNESS_DOWN",
    "KEYCODE_BRIGHTNESS_UP",
    "KEYCODE_CALCULATOR",
    "KEYCODE_CALENDAR",
    "KEYCODE_CAMERA",
    "KEYCODE_CONTACTS",
    "KEYCODE_CONTEXTUAL_INSERT",
    "KEYCODE_CONTEXTUAL_QUERY",
    "KEYCODE_CONTEXTUAL_SEARCH",
    "KEYCODE_DICTATE",
    "KEYCODE_DO_NOT_DISTURB",
    "KEYCODE_DVR",
    "KEYCODE_EMOJI_PICKER",
    "KEYCODE_ENVELOPE",
    "KEYCODE_EXPLORER",
    "KEYCODE_FOCUS",
    "KEYCODE_GUIDE",
    "KEYCODE_KEYBOARD_BACKLIGHT_DOWN",
    "KEYCODE_KEYBOARD_BACKLIGHT_TOGGLE",
    "KEYCODE_KEYBOARD_BACKLIGHT_UP",
    "KEYCODE_LANGUAGE_SWITCH",
    "KEYCODE_MANNER_MODE",
    "KEYCODE_META_LEFT",
    "KEYCODE_META_RIGHT",
    "KEYCODE_MUSIC",
    "KEYCODE_MUTE",
    "KEYCODE_NOTIFICATION",
    "KEYCODE_PAIRING",
    "KEYCODE_PROFILE_SWITCH",
    "KEYCODE_RECENT_APPS",
    "KEYCODE_SCREENSHOT",
    "KEYCODE_SETTINGS",
    "KEYCODE_STB_INPUT",
    "KEYCODE_STYLUS_BUTTON_TAIL",
    "KEYCODE_SYSRQ",
    "KEYCODE_TV",
    "KEYCODE_TV_INPUT",
    "KEYCODE_VOICE_ASSIST",
    "KEYCODE_VOLUME_DOWN",
    "KEYCODE_VOLUME_MUTE",
    "KEYCODE_VOLUME_UP",
    "KEYCODE_WAKEUP",
    "KEYCODE_WINDOW",
)

PREFIXES = (
    "KEYCODE_MEDIA_",
    "KEYCODE_SYSTEM_NAVIGATION_",
    "KEYCODE_TV_",
    "KEYCODE_VIDEO_APP_",
    "KEYCODE_FEATURED_APP_",
    "KEYCODE_DEMO_APP_",
    "KEYCODE_STEM_",
)

# A settings file as a user has it, cut down to a few tables; its [keys] table
# lists everything that is refused by default.
DEFAULT_FILE = """\
# uiprobe settings

format_version = 1
defaults_version = 16
press = false

[deny]
words = ["delete", "pay"]
remove = []

[limits]
depth = 5

[keys]
# Keys that act on the whole device.
refuse = [
    "KEYCODE_ACCESSIBILITY",
    "KEYCODE_ALL_APPS",
    "KEYCODE_ASSIST",
    "KEYCODE_AVR_INPUT",
    "KEYCODE_BOOKMARK",
    "KEYCODE_BRIGHTNESS_DOWN",
    "KEYCODE_BRIGHTNESS_UP",
    "KEYCODE_CALCULATOR",
    "KEYCODE_CALENDAR",
    "KEYCODE_CAMERA",
    "KEYCODE_CONTACTS",
    "KEYCODE_CONTEXTUAL_INSERT",
    "KEYCODE_CONTEXTUAL_QUERY",
    "KEYCODE_CONTEXTUAL_SEARCH",
    "KEYCODE_DICTATE",
    "KEYCODE_DO_NOT_DISTURB",
    "KEYCODE_DVR",
    "KEYCODE_EMOJI_PICKER",
    "KEYCODE_ENVELOPE",
    "KEYCODE_EXPLORER",
    "KEYCODE_FOCUS",
    "KEYCODE_GUIDE",
    "KEYCODE_KEYBOARD_BACKLIGHT_DOWN",
    "KEYCODE_KEYBOARD_BACKLIGHT_TOGGLE",
    "KEYCODE_KEYBOARD_BACKLIGHT_UP",
    "KEYCODE_LANGUAGE_SWITCH",
    "KEYCODE_MANNER_MODE",
    "KEYCODE_META_LEFT",
    "KEYCODE_META_RIGHT",
    "KEYCODE_MUSIC",
    "KEYCODE_MUTE",
    "KEYCODE_NOTIFICATION",
    "KEYCODE_PAIRING",
    "KEYCODE_PROFILE_SWITCH",
    "KEYCODE_RECENT_APPS",
    "KEYCODE_SCREENSHOT",
    "KEYCODE_SETTINGS",
    "KEYCODE_STB_INPUT",
    "KEYCODE_STYLUS_BUTTON_TAIL",
    "KEYCODE_SYSRQ",
    "KEYCODE_TV",
    "KEYCODE_TV_INPUT",
    "KEYCODE_VOICE_ASSIST",
    "KEYCODE_VOLUME_DOWN",
    "KEYCODE_VOLUME_MUTE",
    "KEYCODE_VOLUME_UP",
    "KEYCODE_WAKEUP",
    "KEYCODE_WINDOW",
]
# Every key whose name starts with one of these is refused too.
refuse_prefixes = [
    "KEYCODE_MEDIA_",
    "KEYCODE_SYSTEM_NAVIGATION_",
    "KEYCODE_TV_",
    "KEYCODE_VIDEO_APP_",
    "KEYCODE_FEATURED_APP_",
    "KEYCODE_DEMO_APP_",
    "KEYCODE_STEM_",
]
remove = []
"""

# The smallest valid file: it lists nothing.
EMPTY_FILE = """\
format_version = 1
defaults_version = 16
[keys]
refuse = []
refuse_prefixes = []
"""


@pytest.fixture(autouse=True)
def _in_an_empty_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run in an empty folder, so messages name the file as ``uiprobe.toml``."""
    monkeypatch.chdir(tmp_path)


def edited(text: str, *pairs: tuple[str, str]) -> str:
    """Return `text` with each (old, new) pair replaced; `old` is there once."""
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def default_file_removing(*names: str) -> str:
    """Return the default file with `names` in the ``remove`` list of [keys]."""
    items = ", ".join(f'"{name}"' for name in names)
    return edited(DEFAULT_FILE, ("\n]\nremove = []\n", f"\n]\nremove = [{items}]\n"))


def rules_of(text: str) -> KeyRules:
    """Write `text` to the settings file and read its key rules."""
    Path(FILE).write_text(text, encoding="utf-8", newline="\n")
    return read_key_rules(FILE)


def error_of(text: str) -> str:
    """Return the message of the error that reading `text` raises."""
    with pytest.raises(SettingsError) as info:
        rules_of(text)
    return str(info.value)


# -- the built-in lists -------------------------------------------------------------


def test_the_fixed_keys_are_exactly_these() -> None:
    assert sorted(FIXED_DEVICE_KEYS) == list(FIXED)


def test_the_built_in_lists_with_their_versions_are_exactly_these() -> None:
    # A key added later needs a higher version here, or the settings files
    # written before it never receive it.
    assert tuple((1, key) for key in LISTED) == keyrules.REFUSE_KEYS
    assert tuple((1, prefix) for prefix in PREFIXES) == keyrules.REFUSE_PREFIXES


# -- valid files --------------------------------------------------------------------


def test_a_file_with_the_default_lists(tmp_path: Path) -> None:
    path = tmp_path / FILE
    path.write_text(DEFAULT_FILE, encoding="utf-8", newline="\n")
    assert read_key_rules(path) == KeyRules(
        source=path,
        refused_keys=(*LISTED, *FIXED),
        refused_key_prefixes=PREFIXES,
        warnings=(),
    )


def test_the_path_may_be_a_str_and_the_source_is_a_path() -> None:
    assert rules_of(DEFAULT_FILE).source == Path(FILE)


def test_an_empty_file_list_still_refuses_the_fixed_keys() -> None:
    assert rules_of(EMPTY_FILE) == KeyRules(
        source=Path(FILE),
        refused_keys=FIXED,
        refused_key_prefixes=(),
        warnings=(),
    )


def test_added_keys_are_refused_in_the_order_of_the_file() -> None:
    added = 'refuse = ["KEYCODE_F2", "KEYCODE_F1",'
    rules = rules_of(edited(DEFAULT_FILE, ("refuse = [", added)))
    assert rules.refused_keys == ("KEYCODE_F2", "KEYCODE_F1", *LISTED, *FIXED)
    assert rules.refused_key_prefixes == PREFIXES
    assert rules.warnings == ()


def test_added_prefixes_are_refused_in_the_order_of_the_file() -> None:
    added = 'refuse_prefixes = ["KEYCODE_NUMPAD_", "KEYCODE_F",'
    rules = rules_of(edited(DEFAULT_FILE, ("refuse_prefixes = [", added)))
    assert rules.refused_keys == (*LISTED, *FIXED)
    assert rules.refused_key_prefixes == ("KEYCODE_NUMPAD_", "KEYCODE_F", *PREFIXES)
    assert rules.warnings == ()


def test_a_key_deleted_from_the_list_is_the_only_one_that_goes() -> None:
    rules = rules_of(edited(DEFAULT_FILE, ('    "KEYCODE_CAMERA",\n', "")))
    assert rules.refused_keys == (
        *(key for key in LISTED if key != "KEYCODE_CAMERA"),
        *FIXED,
    )
    assert rules.refused_key_prefixes == PREFIXES


def test_a_prefix_deleted_from_the_list_is_the_only_one_that_goes() -> None:
    rules = rules_of(edited(DEFAULT_FILE, ('    "KEYCODE_STEM_",\n', "")))
    assert rules.refused_keys == (*LISTED, *FIXED)
    assert rules.refused_key_prefixes == tuple(
        prefix for prefix in PREFIXES if prefix != "KEYCODE_STEM_"
    )


def test_remove_takes_away_exactly_the_keys_it_names() -> None:
    # KEYCODE_TV is also the start of KEYCODE_TV_INPUT, which must stay.
    rules = rules_of(default_file_removing("KEYCODE_TV", "KEYCODE_VOLUME_UP"))
    assert rules.refused_keys == (
        *(key for key in LISTED if key not in {"KEYCODE_TV", "KEYCODE_VOLUME_UP"}),
        *FIXED,
    )
    assert rules.refused_key_prefixes == PREFIXES
    assert rules.warnings == ()


def test_remove_takes_away_a_prefix_but_not_the_fixed_key_under_it() -> None:
    rules = rules_of(default_file_removing("KEYCODE_TV_"))
    # KEYCODE_TV_INPUT stays by its name, KEYCODE_TV_POWER as a fixed key.
    assert rules.refused_keys == (*LISTED, *FIXED)
    assert rules.refused_key_prefixes == tuple(
        prefix for prefix in PREFIXES if prefix != "KEYCODE_TV_"
    )
    assert rules.warnings == ()


def test_the_remove_list_of_another_table_is_not_used() -> None:
    old = 'words = ["delete", "pay"]\nremove = []'
    new = 'words = ["delete", "pay"]\nremove = ["KEYCODE_VOLUME_UP"]'
    rules = rules_of(edited(DEFAULT_FILE, (old, new)))
    assert rules.refused_keys == (*LISTED, *FIXED)


def test_a_utf8_bom_changes_nothing() -> None:
    Path(FILE).write_bytes(b"\xef\xbb\xbf" + DEFAULT_FILE.encode())
    assert read_key_rules(FILE) == rules_of(DEFAULT_FILE)
    Path(FILE).write_bytes(b"\xef\xbb\xbf" + EMPTY_FILE.encode())
    assert read_key_rules(FILE).refused_keys == FIXED


# -- the fixed keys -----------------------------------------------------------------


@pytest.mark.parametrize("key", FIXED)
def test_remove_cannot_take_away_a_fixed_key(key: str) -> None:
    rules = rules_of(f'{EMPTY_FILE}remove = ["{key}"]\n')
    assert rules.refused_keys == FIXED
    assert rules.warnings == (
        f"[keys] remove lists {key}, which is always refused; the entry has no effect",
    )


def test_a_fixed_key_that_is_listed_and_removed_stays_refused() -> None:
    text = edited(EMPTY_FILE, ("refuse = []", 'refuse = ["KEYCODE_POWER"]'))
    assert rules_of(text).refused_keys == (
        "KEYCODE_POWER",
        *(key for key in FIXED if key != "KEYCODE_POWER"),
    )
    assert rules_of(f'{text}remove = ["KEYCODE_POWER"]\n').refused_keys == FIXED


# -- lists of an older defaults version ---------------------------------------------


@pytest.fixture
def later_items(monkeypatch: pytest.MonkeyPatch) -> None:
    """Built-in lists with items from several defaults versions (current: 6)."""
    monkeypatch.setattr(keyrules, "DEFAULTS_VERSION", 6)
    monkeypatch.setattr(
        keyrules,
        "REFUSE_KEYS",
        (
            (1, "KEYCODE_F1"),
            (4, "KEYCODE_F4"),
            (5, "KEYCODE_F5"),
            (6, "KEYCODE_F6"),
            (7, "KEYCODE_F7"),
        ),
    )
    monkeypatch.setattr(
        keyrules,
        "REFUSE_PREFIXES",
        (
            (1, "KEYCODE_A_"),
            (4, "KEYCODE_D_"),
            (5, "KEYCODE_E_"),
            (6, "KEYCODE_F_"),
            (7, "KEYCODE_G_"),
        ),
    )


@pytest.mark.usefixtures("later_items")
@pytest.mark.parametrize(
    ("version", "keys", "prefixes"),
    [
        (
            3,
            ("KEYCODE_F4", "KEYCODE_F5", "KEYCODE_F6"),
            ("KEYCODE_D_", "KEYCODE_E_", "KEYCODE_F_"),
        ),
        (4, ("KEYCODE_F5", "KEYCODE_F6"), ("KEYCODE_E_", "KEYCODE_F_")),
        (5, ("KEYCODE_F6",), ("KEYCODE_F_",)),
        (6, (), ()),
    ],
)
def test_an_older_file_receives_what_came_after_it(
    version: int, keys: tuple[str, ...], prefixes: tuple[str, ...]
) -> None:
    rules = rules_of(
        f"""\
format_version = 1
defaults_version = {version}
[keys]
refuse = ["KEYCODE_Z"]
refuse_prefixes = ["KEYCODE_Y_"]
"""
    )
    # Version 1 items the file does not list were deleted by its owner, and
    # version 7 items are newer than the program's own defaults.
    assert rules.refused_keys == ("KEYCODE_Z", *keys, *FIXED)
    assert rules.refused_key_prefixes == ("KEYCODE_Y_", *prefixes)
    assert rules.warnings == ()


@pytest.mark.usefixtures("later_items")
def test_a_later_item_is_not_doubled_and_can_be_removed() -> None:
    rules = rules_of(
        """\
format_version = 1
defaults_version = 4
[keys]
refuse = ["KEYCODE_F6", "KEYCODE_Z"]
refuse_prefixes = ["KEYCODE_F_", "KEYCODE_Y_"]
remove = ["KEYCODE_F5", "KEYCODE_E_"]
"""
    )
    assert rules.refused_keys == ("KEYCODE_F6", "KEYCODE_Z", *FIXED)
    assert rules.refused_key_prefixes == ("KEYCODE_F_", "KEYCODE_Y_")
    assert rules.warnings == ()


@pytest.mark.usefixtures("later_items")
def test_a_later_prefix_counts_for_the_warning_about_remove() -> None:
    rules = rules_of(
        """\
format_version = 1
defaults_version = 5
[keys]
refuse = []
refuse_prefixes = []
remove = ["KEYCODE_F_KEY"]
"""
    )
    assert rules.refused_key_prefixes == ("KEYCODE_F_",)
    assert rules.warnings == (
        "[keys] remove lists KEYCODE_F_KEY, which a refused prefix still covers;"
        " the entry has no effect",
    )


def test_a_file_of_version_1_with_the_default_lists_gives_the_same_lists() -> None:
    old = edited(DEFAULT_FILE, ("defaults_version = 16", "defaults_version = 1"))
    assert rules_of(old) == rules_of(DEFAULT_FILE)


# -- the warnings -------------------------------------------------------------------


def test_the_warnings_name_the_entries_that_change_nothing() -> None:
    rules = rules_of(
        default_file_removing(
            "KEYCODE_MEDIA_PLAY",
            "KEYCODE_VOLUME_UP",
            "KEYCODE_TV_POWER",
            "KEYCODE_STEM_1",
            "KEYCODE_CALL",
        )
    )
    # First the fixed keys, then the covered ones. KEYCODE_TV_POWER is both
    # and gets one warning.
    assert rules.warnings == (
        "[keys] remove lists KEYCODE_TV_POWER, which is always refused;"
        " the entry has no effect",
        "[keys] remove lists KEYCODE_CALL, which is always refused;"
        " the entry has no effect",
        "[keys] remove lists KEYCODE_MEDIA_PLAY, which a refused prefix still covers;"
        " the entry has no effect",
        "[keys] remove lists KEYCODE_STEM_1, which a refused prefix still covers;"
        " the entry has no effect",
    )
    assert rules.refused_keys == (
        *(key for key in LISTED if key != "KEYCODE_VOLUME_UP"),
        *FIXED,
    )
    assert rules.refused_key_prefixes == PREFIXES


def test_no_warning_for_a_key_whose_prefix_is_removed_as_well() -> None:
    text = edited(
        EMPTY_FILE, ("refuse_prefixes = []", 'refuse_prefixes = ["KEYCODE_MEDIA_"]')
    )
    rules = rules_of(f'{text}remove = ["KEYCODE_MEDIA_PLAY", "KEYCODE_MEDIA_"]\n')
    assert rules.refused_key_prefixes == ()
    assert rules.warnings == ()


@pytest.mark.parametrize(
    ("removed", "prefixes", "warnings"),
    [
        ((), ("KEYCODE_MEDIA_",), ()),
        (("KEYCODE_F1",), (), ()),
        (("KEYCODE_MEDIA",), ("KEYCODE_MEDIA_",), ()),
        (("KEYCODE_F1", "KEYCODE_A"), ("KEYCODE_MEDIA_", "KEYCODE_TV_"), ()),
        (
            ("KEYCODE_TV_INPUT",),
            ("KEYCODE_MEDIA_", "KEYCODE_TV_"),
            (
                "[keys] remove lists KEYCODE_TV_INPUT, which a refused prefix still"
                " covers; the entry has no effect",
            ),
        ),
        (
            ("KEYCODE_POWER",),
            (),
            (
                "[keys] remove lists KEYCODE_POWER, which is always refused;"
                " the entry has no effect",
            ),
        ),
    ],
)
def test_removal_warnings(
    removed: tuple[str, ...], prefixes: tuple[str, ...], warnings: tuple[str, ...]
) -> None:
    assert removal_warnings(removed, prefixes) == warnings


# -- the small parts ----------------------------------------------------------------


def test_with_fixed_keys_appends_the_missing_ones_in_order() -> None:
    assert with_fixed_keys(()) == FIXED
    assert with_fixed_keys(["KEYCODE_F1"]) == ("KEYCODE_F1", *FIXED)
    assert with_fixed_keys(("KEYCODE_SLEEP", "KEYCODE_A")) == (
        "KEYCODE_SLEEP",
        "KEYCODE_A",
        *(key for key in FIXED if key != "KEYCODE_SLEEP"),
    )
    assert with_fixed_keys(FIXED[::-1]) == FIXED[::-1]


@pytest.mark.parametrize(
    "name",
    ["KEYCODE_A", "KEYCODE_0", "KEYCODE_MEDIA_", "KEYCODE__", "KEYCODE_" + "A" * 40],
)
def test_key_identity_is_the_name_itself(name: str) -> None:
    assert key_identity(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "KEYCODE_",
        "KEYCODE_" + "A" * 41,
        "KEYCODE_volume_up",
        "keycode_volume_up",
        "VOLUME_UP",
        "volume_up",
        " KEYCODE_A",
        "KEYCODE_A ",
        "KEYCODE_A\n",
        "KEYCODE_A-B",
        "KEYCODE_*",
        "KEYCODE_\N{ARABIC-INDIC DIGIT THREE}",
        "KEYCODE_\N{LATIN CAPITAL LETTER A WITH DIAERESIS}",
    ],
)
def test_key_identity_refuses_anything_else(name: str) -> None:
    with pytest.raises(ValueError, match="does not match") as info:
        key_identity(name)
    assert str(info.value) == f"{name!r} does not match KEYCODE_[A-Z0-9_]{{1,40}}"


# -- what is checked and what is not ------------------------------------------------


@pytest.mark.parametrize(
    "pair",
    [
        ("[limits]\n", "[limits]\nsurprise = 1\n"),
        ("depth = 5", 'depth = "five"'),
        ("press = false", "press = 3"),
        ("press = false", "surprise = 3"),
        ("[limits]\n", "[limitz]\n"),
        ('words = ["delete", "pay"]', 'words = "delete"'),
    ],
)
def test_a_mistake_in_another_table_is_ignored(pair: tuple[str, str]) -> None:
    assert rules_of(edited(DEFAULT_FILE, pair)) == KeyRules(
        source=Path(FILE),
        refused_keys=(*LISTED, *FIXED),
        refused_key_prefixes=PREFIXES,
        warnings=(),
    )


@pytest.mark.parametrize(
    ("pair", "detail"),
    [
        (("format_version = 1\n", ""), "format_version: is missing"),
        (
            ("format_version = 1\n", 'format_version = "1"\n'),
            "format_version: must be an integer",
        ),
        (
            ("format_version = 1\n", "format_version = true\n"),
            "format_version: must be an integer",
        ),
        (
            ("format_version = 1\n", "format_version = 0\n"),
            "format_version: must be 1, not 0",
        ),
        (
            ("format_version = 1\n", "format_version = 2\n"),
            "format_version: must be 1, not 2",
        ),
        (("defaults_version = 16\n", ""), "defaults_version: is missing"),
        (
            ("defaults_version = 16\n", "defaults_version = 16.0\n"),
            "defaults_version: must be an integer",
        ),
        (
            ("defaults_version = 16\n", "defaults_version = 0\n"),
            "defaults_version: must be from 1 to 16, not 0",
        ),
        (
            ("defaults_version = 16\n", "defaults_version = 17\n"),
            "defaults_version: must be from 1 to 16, not 17",
        ),
    ],
)
def test_the_two_versions_are_checked(pair: tuple[str, str], detail: str) -> None:
    assert error_of(edited(EMPTY_FILE, pair)) == f"{FILE}: {detail}"


@pytest.mark.parametrize(
    ("pair", "detail"),
    [
        (("[keys]\n", "[keyz]\n"), "[keys]: the table is missing"),
        (("[keys]\n", "[[keys]]\n"), "[keys]: must be a table"),
        (("[keys]\n", "[keys]\nsurprise = 1\n"), "[keys] surprise: unknown key"),
        (("refuse = []\n", ""), "[keys] refuse: is missing"),
        (("refuse_prefixes = []\n", ""), "[keys] refuse_prefixes: is missing"),
        (
            ("refuse = []\n", 'refuse = "KEYCODE_F1"\n'),
            "[keys] refuse: must be a list of strings",
        ),
        (
            ("refuse_prefixes = []\n", 'refuse_prefixes = "KEYCODE_F"\n'),
            "[keys] refuse_prefixes: must be a list of strings",
        ),
        (
            ("refuse = []\n", 'refuse = []\nremove = "KEYCODE_F1"\n'),
            "[keys] remove: must be a list of strings",
        ),
        (
            ("refuse = []\n", 'refuse = ["KEYCODE_F1", 26]\n'),
            "[keys] refuse: must hold only strings, found 26",
        ),
        (
            ("refuse_prefixes = []\n", 'refuse_prefixes = ["KEYCODE_F", 26]\n'),
            "[keys] refuse_prefixes: must hold only strings, found 26",
        ),
        (
            ("refuse = []\n", 'refuse = []\nremove = ["KEYCODE_F1", 26]\n'),
            "[keys] remove: must hold only strings, found 26",
        ),
        (
            ("refuse = []\n", f'refuse = ["{"A" * 1000}"]\n'),
            f"[keys] refuse: '{'A' * 59}...",
        ),
        (
            ("refuse = []\n", 'refuse = ["power"]\n'),
            "[keys] refuse: 'power' does not match KEYCODE_[A-Z0-9_]{1,40}",
        ),
        (
            ("refuse_prefixes = []\n", 'refuse_prefixes = ["KEYCODE_"]\n'),
            "[keys] refuse_prefixes: 'KEYCODE_' does not match KEYCODE_[A-Z0-9_]{1,40}",
        ),
        (
            ("refuse = []\n", 'refuse = []\nremove = ["KEYCODE_*"]\n'),
            "[keys] remove: 'KEYCODE_*' does not match KEYCODE_[A-Z0-9_]{1,40}",
        ),
        (
            ("refuse = []\n", 'refuse = ["KEYCODE_F1", "KEYCODE_F1"]\n'),
            "[keys] refuse: duplicate entry 'KEYCODE_F1'",
        ),
        (
            (
                "refuse_prefixes = []\n",
                'refuse_prefixes = ["KEYCODE_F", "KEYCODE_F"]\n',
            ),
            "[keys] refuse_prefixes: duplicate entry 'KEYCODE_F'",
        ),
        (
            (
                "refuse = []\n",
                'refuse = []\nremove = ["KEYCODE_F1", "KEYCODE_F1"]\n',
            ),
            "[keys] remove: duplicate entry 'KEYCODE_F1'",
        ),
    ],
)
def test_the_keys_table_is_checked(pair: tuple[str, str], detail: str) -> None:
    assert error_of(edited(EMPTY_FILE, pair)) == f"{FILE}: {detail}"


def test_a_newer_format_is_reported_before_an_unknown_key() -> None:
    text = edited(
        EMPTY_FILE,
        ("format_version = 1", "format_version = 2"),
        ("[keys]\n", "[keys]\nsurprise = 1\n"),
    )
    assert error_of(text) == f"{FILE}: format_version: must be 1, not 2"


# -- files that cannot be read ------------------------------------------------------


def test_a_file_that_is_not_toml_fails() -> None:
    text = EMPTY_FILE + "[deny\n"
    with pytest.raises(tomllib.TOMLDecodeError) as info:
        tomllib.loads(text)
    assert error_of(text) == f"{FILE}: the TOML could not be parsed: {info.value}"


@pytest.mark.parametrize(
    ("data", "detail"),
    [
        (
            b"\xff\xfe" + EMPTY_FILE.encode("utf-16-le"),
            "the file is UTF-16; save it as UTF-8",
        ),
        (
            EMPTY_FILE.encode() + b"# \xc3\n",
            "line 6 is not valid UTF-8; save the file as UTF-8",
        ),
    ],
    ids=["utf16", "bad_utf8"],
)
def test_a_file_in_another_encoding_fails(data: bytes, detail: str) -> None:
    Path(FILE).write_bytes(data)
    with pytest.raises(SettingsError) as info:
        read_key_rules(FILE)
    assert str(info.value) == f"{FILE}: {detail}"


def test_a_missing_file_fails() -> None:
    with pytest.raises(SettingsError) as info:
        read_key_rules("missing.toml")
    assert str(info.value) == "missing.toml: no such file"
