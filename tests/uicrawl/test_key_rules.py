"""`uidrive.keyrules.read_key_rules`: the ``[keys]`` lists that ``uidrive key`` reads.

For a valid file it gives the very lists the crawl's reader of the whole
file gives (`uicrawl.settings.load_settings`). It checks only the two
version numbers and ``[keys]``, with the same messages, so a broken other
table is not its business; a file that is not valid TOML still fails.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from uicrawl.settings import SETTINGS_FILE, load_settings, render_default_settings
from uidrive.keyrules import read_key_rules
from uidrive.settingsfile import SettingsError

if TYPE_CHECKING:
    from pathlib import Path


def write(folder: Path, text: str) -> Path:
    path = folder / SETTINGS_FILE
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def edited(*pairs: tuple[str, str]) -> str:
    text = render_default_settings()
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


def keys_part(text: str) -> tuple[str, str]:
    """The text up to and from the ``[keys]`` table."""
    head, sep, tail = text.partition("\n[keys]\n")
    assert sep
    return head, sep + tail


@pytest.mark.parametrize(
    "variant",
    ["default", "removed", "added", "prefixes", "older", "fixed_removed", "bom"],
)
def test_the_lists_are_those_of_the_whole_file_reader(
    tmp_path: Path, variant: str
) -> None:
    text = render_default_settings()
    head, keys = keys_part(text)
    if variant == "removed":
        keys = keys.replace("remove = []", 'remove = ["KEYCODE_VOLUME_UP"]', 1)
    elif variant == "added":
        keys = keys.replace("refuse = [", 'refuse = ["KEYCODE_F1", ', 1)
    elif variant == "prefixes":
        keys = keys.replace(
            "refuse_prefixes = [", 'refuse_prefixes = ["KEYCODE_F", ', 1
        )
    elif variant == "older":
        head = head.replace("defaults_version = 16", "defaults_version = 3", 1)
    elif variant == "fixed_removed":
        keys = keys.replace("remove = []", 'remove = ["KEYCODE_POWER"]', 1)
    path = write(tmp_path, head + keys)
    if variant == "bom":
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    whole = load_settings(path)
    rules = read_key_rules(path)
    assert rules.refused_keys == whole.refused_keys
    assert rules.refused_key_prefixes == whole.refused_key_prefixes
    assert rules.source == whole.source
    assert set(rules.warnings) <= set(whole.warnings)
    assert all(warning.startswith("[keys] ") for warning in rules.warnings)


@pytest.mark.parametrize(
    "pairs",
    [
        (("[limits]\n", "[limits]\nsurprise = 1\n"),),
        (("depth = 5", 'depth = "five"'),),
        (("press = false", "press = 3"),),
        (("[rules]\n", "[ruless]\n"),),
    ],
)
def test_another_broken_table_is_not_checked(tmp_path: Path, pairs) -> None:
    path = write(tmp_path, edited(*pairs))
    with pytest.raises(SettingsError):
        load_settings(path)
    broken = read_key_rules(path)
    default = read_key_rules(write(tmp_path, edited()))
    assert broken.refused_keys == default.refused_keys
    assert broken.refused_key_prefixes == default.refused_key_prefixes


@pytest.mark.parametrize(
    ("pairs", "detail"),
    [
        ((("[keys]\n", "[keyz]\n"),), "[keys]: the table is missing"),
        ((("[keys]\n", "[keys]\nsurprise = 1\n"),), "[keys] surprise: unknown key"),
        ((("defaults_version = 16", "defaults_version = 0"),), "defaults_version"),
        ((("defaults_version = 16\n", ""),), "defaults_version: is missing"),
        ((("format_version = 1", 'format_version = "1"'),), "format_version"),
    ],
)
def test_its_own_table_and_the_versions_are_checked(
    tmp_path: Path, pairs, detail: str
) -> None:
    path = write(tmp_path, edited(*pairs))
    with pytest.raises(SettingsError) as info:
        read_key_rules(path)
    assert str(info.value).startswith(f"{path}: ")
    assert detail in str(info.value)
    with pytest.raises(SettingsError) as whole:
        load_settings(path)
    if "missing" not in detail or "[keys]" not in detail:
        # The whole-file reader names the unknown [keyz] first.
        assert str(whole.value) == str(info.value)


@pytest.mark.parametrize(
    "data",
    [b"[deny\n", b"\xff\xfe" + "x = 1\n".encode("utf-16-le"), b"x = \xc3\n"],
    ids=["toml", "utf16", "utf8"],
)
def test_a_file_that_cannot_be_parsed_fails(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / SETTINGS_FILE
    path.write_bytes(data)
    with pytest.raises(SettingsError) as info:
        read_key_rules(path)
    with pytest.raises(SettingsError) as whole:
        load_settings(path)
    assert str(whole.value) == str(info.value)


def test_a_missing_file_fails_as_for_the_crawl(tmp_path: Path) -> None:
    path = tmp_path / "nope.toml"
    with pytest.raises(SettingsError, match="no such file") as info:
        read_key_rules(path)
    with pytest.raises(SettingsError) as whole:
        load_settings(path)
    assert str(whole.value) == str(info.value)


def test_the_size_limit_is_still_a_name_of_the_crawls_settings_module() -> None:
    from uicrawl import settings
    from uidrive import settingsfile

    assert settings.MAX_SETTINGS_BYTES is settingsfile.MAX_SETTINGS_BYTES
    assert settings.MAX_SETTINGS_BYTES == 1024 * 1024
