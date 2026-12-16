"""Tests for runs_dir: the settings key that gives a pressing crawl its run folder."""

from __future__ import annotations

import json
import ntpath
import os
import posixpath
import re
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from adbwire.select import IDENTITY_COMMAND
from tests.fake_device import FakeAndroid
from tests.helpers import no_out_message
from uicrawl import cli, crawl_driver, runlog
from uicrawl import settings as settings_module
from uicrawl.cli import crawl_dry, crawl_press
from uicrawl.settings import (
    SETTINGS_FILE,
    SettingsError,
    _shown,
    load_settings,
    render_default_settings,
)
from uiprobe._clishared import _parse_args
from uiprobe.errors import AdbError

from .crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT
from .test_cli_crawl_settings_press import (
    FAST,
    device_writes,
    settings_text,
    write_settings,
)

if TYPE_CHECKING:
    from tests.adbwire.fake_adb_server import FakeAdbServer

STAMP = "20261125-101500"
MOUNT_POINT = 0xA0000003  # IO_REPARSE_TAG_MOUNT_POINT: a junction
NAME = f"{SHOP}-{STAMP}"
PRESS_NEEDS_OUT = no_out_message(SETTINGS_FILE, press_in_file=False)


@pytest.fixture
def android(fake_adb: FakeAdbServer) -> FakeAndroid:
    return FakeAndroid(fake_adb, SERIAL, SCREENS, start="home", transport_id=TRANSPORT)


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crawl_dry, "_run_stamp", lambda: STAMP)
    return tmp_path


def with_runs_dir(value: str, *, press: bool = True) -> str:
    """The generated file with press and an active runs_dir line."""
    text = settings_text(press=press)
    line = '# runs_dir = "uiprobe-runs"\n'
    assert text.count(line) == 1
    return text.replace(line, f"runs_dir = {json.dumps(value)}\n")


def crawl(
    capsys: pytest.CaptureFixture[str], fake_adb: FakeAdbServer, *argv: str
) -> tuple[int, str, str]:
    code = cli.run(["--adb-server", fake_adb.address, "crawl", SHOP, *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def error_of(text: str) -> dict[str, Any]:
    return json.loads(text)["error"]


# --- where the run folder goes ------------------------------------------------


@pytest.mark.usefixtures("android")
def test_a_relative_runs_dir_counts_from_the_settings_file(fake_adb, capsys, here):
    folder = here / "project"
    (folder / "runs").mkdir(parents=True)
    write_settings(folder, with_runs_dir("runs"))
    elsewhere = here / "elsewhere"
    elsewhere.mkdir()
    os.chdir(elsewhere)
    config = str(Path("..", "project", SETTINGS_FILE))
    code, text, err = crawl(capsys, fake_adb, "--config", config, *FAST, "--json")
    assert code == 0
    run = Path("..", "project", "runs", NAME)
    assert err.splitlines()[3] == f"run folder: {run} (runs_dir in {config})"
    result = json.loads(text)
    assert result["press_source"] == "file"
    assert result["out_source"] == "file"
    assert (folder / "runs" / NAME / "run.json").exists()
    assert sorted(p.name for p in elsewhere.iterdir()) == []


@pytest.mark.usefixtures("android")
def test_an_absolute_runs_dir_is_used_as_is(fake_adb, capsys, here):
    runs = here / "all-runs"
    runs.mkdir()
    write_settings(here, with_runs_dir(str(runs)))
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--actions", "2")
    assert code == 0
    assert f"run folder: {runs / NAME} (runs_dir in {SETTINGS_FILE})" in text
    assert (runs / NAME / "run.json").exists()


@pytest.mark.usefixtures("android")
def test_press_without_out_uses_runs_dir(fake_adb, capsys, here):
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs", press=False))
    code, text, _err = crawl(capsys, fake_adb, "--press", *FAST, "--json")
    assert code == 0
    result = json.loads(text)
    assert (result["press_source"], result["out_source"]) == ("option", "file")
    assert Path(result["out"]) == here / "runs" / NAME
    assert (here / "runs" / NAME / "run.json").exists()


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize("switch", [[], ["--press"]])
def test_out_wins_over_runs_dir(fake_adb, capsys, here, switch):
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    out = here / "mine"
    code, text, err = crawl(
        capsys, fake_adb, *switch, "--out", str(out), *FAST, "--json"
    )
    assert code == 0
    assert err.splitlines()[3] == f"run folder: {out} (--out)"
    assert json.loads(text)["out_source"] == "option"
    assert (out / "run.json").exists()
    assert list((here / "runs").iterdir()) == []


@pytest.mark.parametrize(
    ("press", "switch", "message"),
    [
        (
            True,
            [],
            no_out_message(SETTINGS_FILE, press_in_file=True),
        ),
        (False, ["--press"], PRESS_NEEDS_OUT),
    ],
)
def test_without_out_or_runs_dir_the_run_asks_for_out(
    fake_adb, android, capsys, here, connections, press, switch, message
):
    write_settings(here, settings_text(press=press))
    code, text, err = crawl(capsys, fake_adb, *switch)
    assert (code, text) == (2, "")
    assert err == f"uicrawl: error: {message}\n"
    assert fake_adb.requests == []
    assert connections == []
    assert android.inputs == []


@pytest.mark.usefixtures("here")
def test_press_without_out_and_without_a_file_gets_the_file_guidance(
    fake_adb, android, capsys
):
    code, _text, err = crawl(capsys, fake_adb, "--press")
    assert code == 2
    assert "crawl needs a settings file and none was found" in err
    assert "add --config PATH to the same command" in err
    assert fake_adb.requests == []
    assert android.inputs == []


# --- the parent folder ----------------------------------------------------------


@pytest.mark.parametrize("as_json", [False, True])
def test_a_missing_runs_dir_says_what_to_do(
    fake_adb, android, capsys, here, connections, as_json
):
    write_settings(here, with_runs_dir("runs"))
    code, text, err = crawl(capsys, fake_adb, *(["--json"] if as_json else []))
    assert code == 1
    message = (
        f"the folder for run folders runs (runs_dir in {SETTINGS_FILE}) does not"
        " exist; create that folder, or add --out DIR"
    )
    if as_json:
        error = error_of(text)
        assert (error["code"], error["message"]) == ("run_folder_error", message)
        assert error["details"] == {"path": "runs"}
    else:
        assert err == f"uicrawl: error: {message}\n"
    assert fake_adb.requests == []
    assert connections == []
    assert android.inputs == []
    assert sorted(p.name for p in here.iterdir()) == [SETTINGS_FILE]


@pytest.mark.usefixtures("android")
def test_a_runs_dir_that_is_a_file_is_refused(fake_adb, capsys, here):
    (here / "runs").write_text("x", encoding="utf-8")
    write_settings(here, with_runs_dir("runs"))
    code, _text, err = crawl(capsys, fake_adb)
    assert code == 1
    assert "runs (runs_dir in uiprobe.toml) is not a folder" in err
    assert fake_adb.requests == []


@pytest.mark.usefixtures("android")
def test_a_runs_dir_that_is_a_link_is_refused(fake_adb, capsys, here):
    (here / "real").mkdir()
    try:
        (here / "runs").symlink_to(here / "real", target_is_directory=True)
    except OSError:
        pytest.skip("this system cannot make a link here")
    write_settings(here, with_runs_dir("runs"))
    code, _text, err = crawl(capsys, fake_adb)
    assert code == 1
    assert "runs (runs_dir in uiprobe.toml) is a link" in err
    assert fake_adb.requests == []
    assert list((here / "real").iterdir()) == []


@pytest.mark.usefixtures("android")
def test_a_runs_dir_that_is_a_junction_is_refused(fake_adb, capsys, here, monkeypatch):
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    original = os.path.isjunction

    def junction_at_runs(path: str) -> bool:
        return path == "runs" or original(path)

    monkeypatch.setattr(os.path, "isjunction", junction_at_runs)
    code, _text, err = crawl(capsys, fake_adb)
    assert code == 1
    assert err == (
        f"uicrawl: error: the folder for run folders runs (runs_dir in"
        f" {SETTINGS_FILE}) is a link or junction; give the folder it points to"
        " in runs_dir, or add --out DIR\n"
    )
    assert fake_adb.requests == []
    assert list((here / "runs").iterdir()) == []


@pytest.mark.usefixtures("android")
def test_another_reparse_point_is_accepted(fake_adb, capsys, here, monkeypatch):
    # A folder with the reparse point attribute that is neither a link nor a
    # junction (a cloud-file placeholder, say) is an ordinary folder here.
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    original = os.lstat

    class Placeholder:
        st_mode = stat.S_IFDIR | 0o700
        st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
        st_reparse_tag = 0x9000001A  # a cloud-file tag, not a mount point

    def placeholder_at_runs(path: str, *args: object, **kwargs: object) -> object:
        if path == "runs":
            return Placeholder()
        return original(path, *args, **kwargs)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(os, "lstat", placeholder_at_runs)
    code, _text, _err = crawl(capsys, fake_adb, *FAST, "--actions", "2")
    assert code == 0
    assert (runs / NAME / "run.json").exists()


@pytest.mark.usefixtures("android")
def test_a_mount_point_in_the_first_lstat_is_refused(
    fake_adb, capsys, here, monkeypatch
):
    # One read decides: a junction seen by lstat is refused even when
    # isjunction, asked afterwards, says no (the folder was swapped back).
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    original = os.lstat

    class Junction:
        st_mode = stat.S_IFDIR | 0o700
        st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
        st_reparse_tag = MOUNT_POINT

    def junction_at_runs(path: str, *args: object, **kwargs: object) -> object:
        if path == "runs":
            return Junction()
        return original(path, *args, **kwargs)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(os, "lstat", junction_at_runs)
    monkeypatch.setattr(os.path, "isjunction", lambda _path: False)
    # The constant exists only on Windows; give it its Windows value here.
    monkeypatch.setattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", MOUNT_POINT, raising=False)
    code, _text, err = crawl(capsys, fake_adb)
    assert code == 1
    assert "is a link or junction" in err
    assert fake_adb.requests == []


@pytest.mark.parametrize("from_file", [False, True])
@pytest.mark.parametrize("parent_kind", ["missing", "file"])
def test_an_out_without_a_parent_folder_is_refused_before_the_device(
    fake_adb, android, capsys, here, connections, from_file, parent_kind
):
    write_settings(here, settings_text(press=from_file))
    if parent_kind == "file":
        (here / "parent").write_text("x", encoding="utf-8")
    out = here / "parent" / "child"
    switch = [] if from_file else ["--press"]
    code, text, _err = crawl(capsys, fake_adb, *switch, "--out", str(out), "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert _shown(str(here / "parent")) in error["message"]
    assert "out" not in error["details"]
    assert fake_adb.requests == []
    assert connections == []
    assert android.inputs == []
    assert not out.exists()


@pytest.mark.parametrize("from_file", [False, True])
def test_an_existing_out_is_refused_before_the_device(
    fake_adb, android, capsys, here, connections, from_file
):
    write_settings(here, settings_text(press=from_file))
    taken = here / "taken"
    taken.mkdir()
    switch = [] if from_file else ["--press"]
    code, text, _err = crawl(capsys, fake_adb, *switch, "--out", str(taken), "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert "already exists" in str(error["message"])
    assert "out" not in error["details"]
    assert fake_adb.requests == []
    assert connections == []
    assert android.inputs == []


@pytest.mark.usefixtures("android")
def test_a_drive_relative_run_folder_is_refused_before_the_device(
    fake_adb, capsys, here, connections, monkeypatch
):
    # On Windows, --config D:rules.toml with a relative runs_dir names a folder
    # relative to drive D's own working folder; the early check refuses it as
    # the run would. Faked here, where such paths do not exist.
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    monkeypatch.setattr(
        runlog, "depends_on_a_drive_folder", lambda path: path.startswith("runs")
    )
    code, _text, err = crawl(capsys, fake_adb)
    assert code == 1
    assert "on Windows give a full path with its drive" in err
    assert fake_adb.requests == []
    assert connections == []
    assert list((here / "runs").iterdir()) == []


@pytest.mark.usefixtures("android")
def test_a_link_above_the_last_part_is_followed(fake_adb, capsys, here):
    (here / "real" / "runs").mkdir(parents=True)
    try:
        (here / "via").symlink_to(here / "real", target_is_directory=True)
    except OSError:
        pytest.skip("this system cannot make a link here")
    write_settings(here, with_runs_dir("via/runs"))
    code, _text, _err = crawl(capsys, fake_adb, *FAST, "--actions", "2")
    assert code == 0
    assert (here / "real" / "runs" / NAME / "run.json").exists()


# --- the run folder's name -------------------------------------------------------


@pytest.mark.usefixtures("android")
def test_a_taken_name_gets_the_next_number(fake_adb, capsys, here):
    runs = here / "runs"
    runs.mkdir()
    (runs / NAME).write_text("not a folder", encoding="utf-8")
    try:
        (runs / f"{NAME}-2").symlink_to(here / "missing")  # a broken link
    except OSError:
        (runs / f"{NAME}-2").mkdir()
    write_settings(here, with_runs_dir("runs"))
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 0
    assert Path(json.loads(text)["out"]) == runs / f"{NAME}-3"
    assert (runs / f"{NAME}-3" / "run.json").exists()
    assert (runs / NAME).read_text(encoding="utf-8") == "not a folder"


def test_every_name_taken_is_an_error(fake_adb, android, capsys, here):
    runs = here / "runs"
    runs.mkdir()
    (runs / NAME).mkdir()
    for number in range(2, 100):
        (runs / f"{NAME}-{number}").mkdir()
    write_settings(here, with_runs_dir("runs"))
    code, text, _err = crawl(capsys, fake_adb, "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert f"{NAME} and {NAME}-2 to {NAME}-99 all exist" in str(error["message"])
    assert fake_adb.requests == []
    assert android.inputs == []
    assert len(list(runs.iterdir())) == 99


def take_planned_name(
    monkeypatch: pytest.MonkeyPatch, *, make: bool = True
) -> list[str]:
    """Let another crawl make the planned folder after the plan, before the run's."""
    original = crawl_press.crawl_run
    planned: list[str] = []

    def someone_else_first(device: object, package: str, out: str, **kwargs: object):
        planned.append(out)
        if make:
            Path(out).mkdir()  # another crawl takes the picked name
            (Path(out) / "theirs.txt").write_text("theirs", encoding="utf-8")
        return original(device, package, out, **kwargs)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(crawl_press, "crawl_run", someone_else_first)
    return planned


@pytest.mark.usefixtures("android")
def test_a_name_taken_between_the_pick_and_the_early_check_moves_on(
    fake_adb, capsys, here, monkeypatch
):
    # The first lookup of the picked name says missing, the second says present.
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    real = crawl_dry.check_new_path
    calls: list[str] = []

    def other_crawl_after_the_first_lookup(path: str) -> None:
        real(path)
        calls.append(path)
        if len(calls) == 1:
            Path(path).mkdir()

    monkeypatch.setattr(crawl_dry, "check_new_path", other_crawl_after_the_first_lookup)
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 0
    assert Path(json.loads(text)["out"]) == runs / f"{NAME}-2"
    assert (runs / f"{NAME}-2" / "run.json").exists()
    assert list((runs / NAME).iterdir()) == []


def test_an_explicit_out_made_between_two_lookups_is_still_refused(
    fake_adb, android, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=False))
    real = runlog.check_new_path
    calls: list[str] = []

    def other_crawl_after_the_first_lookup(path: str) -> None:
        real(path)
        calls.append(path)
        if len(calls) == 1:
            Path(path).mkdir()

    monkeypatch.setattr(runlog, "check_new_path", other_crawl_after_the_first_lookup)
    code, text, _err = crawl(capsys, fake_adb, "--press", "--out", "mine", "--json")
    assert code == 1
    assert "already exists" in str(error_of(text)["message"])
    assert android.inputs == []
    assert list((here / "mine").iterdir()) == []


def test_a_last_name_taken_in_a_race_with_free_names_gives_a_true_message(
    fake_adb, android, capsys, here, monkeypatch
):
    runs = here / "runs"
    runs.mkdir()
    for number in range(1, 99):
        (runs / (NAME if number == 1 else f"{NAME}-{number}")).mkdir()
    write_settings(here, with_runs_dir("runs"))
    original = crawl_press.crawl_run

    def swap(device: object, package: str, out: str, **kwargs: object):
        assert out.endswith(f"{NAME}-99")
        Path(out).mkdir()  # the other crawl takes the last name ...
        (runs / NAME).rmdir()  # ... and an earlier one is free again
        return original(device, package, out, **kwargs)  # ty: ignore[invalid-argument-type]

    monkeypatch.setattr(crawl_press, "crawl_run", swap)
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 1
    message = str(error_of(text)["message"])
    assert "all exist" not in message
    assert f"{NAME}-99, was taken by another run" in message
    assert device_writes(fake_adb) == []
    assert android.inputs == []


@pytest.mark.usefixtures("android")
def test_a_name_taken_in_a_race_moves_to_the_next_number(
    fake_adb, capsys, here, monkeypatch
):
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    planned = take_planned_name(monkeypatch)
    code, text, err = crawl(capsys, fake_adb, *FAST)
    assert code == 0
    real = runs / f"{NAME}-2"
    assert planned == [f"runs{os.sep}{NAME}"]
    assert f"run folder: runs{os.sep}{NAME} (runs_dir in" in text  # the plan
    assert f"run folder: {_shown(str(real))} (the planned name" in text
    assert "was taken)" in text
    assert text.count("run folder:") == 2
    assert (real / "run.json").exists()
    assert sorted(p.name for p in (runs / NAME).iterdir()) == ["theirs.txt"]
    assert "run folder" not in err


@pytest.mark.usefixtures("android")
def test_a_name_taken_in_a_race_shows_the_real_folder_in_json(
    fake_adb, capsys, here, monkeypatch
):
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    take_planned_name(monkeypatch)
    code, text, err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 0
    assert Path(json.loads(text)["out"]) == runs / f"{NAME}-2"
    assert f"run folder: runs{os.sep}{NAME} (runs_dir in" in err  # the plan, stderr


@pytest.mark.usefixtures("android")
def test_without_a_race_the_summary_has_no_taken_note(
    fake_adb, capsys, here, monkeypatch
):
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    take_planned_name(monkeypatch, make=False)
    code, text, _err = crawl(capsys, fake_adb, *FAST)
    assert code == 0
    assert "was taken" not in text
    assert (here / "runs" / NAME / "run.json").exists()


@pytest.mark.usefixtures("android")
def test_two_runs_with_the_same_stamp_both_succeed(fake_adb, capsys, here):
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    outs = []
    for _ in range(2):
        code, text, _err = crawl(capsys, fake_adb, *FAST, "--json")
        assert code == 0
        outs.append(Path(json.loads(text)["out"]))
    assert outs == [runs / NAME, runs / f"{NAME}-2"]
    assert all((out / "run.json").exists() for out in outs)


def test_a_race_for_an_explicit_out_is_still_refused(
    fake_adb, android, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=False))
    target = here / "mine"
    take_planned_name(monkeypatch)
    code, text, _err = crawl(
        capsys, fake_adb, *FAST, "--press", "--out", "mine", "--json"
    )
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert "already exists" in str(error["message"])
    assert "out" not in error["details"]  # the folder is not this run's
    assert device_writes(fake_adb) == []
    assert android.inputs == []
    assert sorted(p.name for p in target.iterdir()) == ["theirs.txt"]
    assert [p.name for p in here.iterdir() if p.name != "uiprobe.toml"] == ["mine"]


@pytest.mark.usefixtures("android")
def test_the_last_number_is_still_used_in_a_race(fake_adb, capsys, here, monkeypatch):
    runs = here / "runs"
    runs.mkdir()
    for number in range(2, 99):
        (runs / f"{NAME}-{number}").mkdir()
    write_settings(here, with_runs_dir("runs"))
    # The pick is NAME (free); the race takes it, and -2 to -98 exist: -99 is
    # the last name to try and the race took nothing there, so it is made.
    take_planned_name(monkeypatch)
    code, _text, _err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 0
    assert (runs / f"{NAME}-99" / "run.json").exists()


def test_exhausting_every_number_in_a_race_gives_the_main_error(
    fake_adb, android, capsys, here, monkeypatch
):
    runs = here / "runs"
    runs.mkdir()
    for number in range(2, 100):
        (runs / f"{NAME}-{number}").mkdir()
    write_settings(here, with_runs_dir("runs"))
    take_planned_name(monkeypatch)
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert f"{NAME} and {NAME}-2 to {NAME}-99 all exist" in str(error["message"])
    assert "out" not in error["details"]
    assert device_writes(fake_adb) == []
    assert android.inputs == []
    assert len(list(runs.iterdir())) == 99  # nothing added, nothing removed


def test_a_run_that_stops_early_leaves_no_folder(fake_adb, capsys, here):
    # No device: the name is picked, and no folder is ever made.
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs"))
    code, _text, _err = crawl(capsys, fake_adb, *FAST)
    assert code != 0
    assert list(runs.iterdir()) == []


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize(
    ("from_file", "flag"), [(False, []), (False, ["--dry-run"]), (True, ["--dry-run"])]
)
def test_a_run_that_presses_nothing_leaves_no_folder(
    fake_adb, capsys, here, from_file, flag
):
    runs = here / "runs"
    runs.mkdir()
    write_settings(here, with_runs_dir("runs", press=from_file))
    code, _text, _err = crawl(capsys, fake_adb, *flag)
    assert code == 0
    assert list(runs.iterdir()) == []


def test_the_name_uses_local_time_without_a_zone():
    assert re.fullmatch(r"[0-9]{8}-[0-9]{6}", crawl_dry._run_stamp())


# --- the device ------------------------------------------------------------------


def test_a_real_device_still_needs_the_option(fake_adb, android, capsys, here):
    android.props["ro.kernel.qemu"] = "0"
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))
    code, text, err = crawl(capsys, fake_adb)
    assert (code, text) == (17, "")
    assert "--allow-real-device" in err
    # The same reads as without runs_dir: the pin's identity, then the check.
    assert [r for r in fake_adb.requests if r.startswith("shell:")] == [
        f"shell:{IDENTITY_COMMAND}",
        "shell:getprop ro.kernel.qemu",
    ]
    assert list((here / "runs").iterdir()) == []
    assert android.inputs == []
    code, _text, _err = crawl(capsys, fake_adb, "--allow-real-device", *FAST)
    assert code == 0
    assert (here / "runs" / NAME / "run.json").exists()


# --- the switch lines after a dry run ----------------------------------------------

ALWAYS = (
    f"to always press: set press = true in {SETTINGS_FILE}, and runs_dir (the"
    " folder that gets the run folders) or --out DIR on each run"
)


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize(
    ("runs_dir", "dry_run", "line"),
    [
        (True, False, "to press this time: add --press to the same command"),
        (
            True,
            True,
            "to press this time: remove --dry-run and add --press to the same command",
        ),
        (False, False, "to press this time: add --press --out DIR to the same command"),
        (
            False,
            True,
            "to press this time: remove --dry-run and add --press --out DIR to the"
            " same command",
        ),
    ],
)
def test_the_switch_line_follows_runs_dir(
    fake_adb, capsys, here, runs_dir, dry_run, line
):
    text = with_runs_dir("runs", press=False) if runs_dir else settings_text()
    write_settings(here, text)
    code, out, _err = crawl(capsys, fake_adb, *(["--dry-run"] * dry_run))
    assert code == 0
    assert out.splitlines()[-2:] == [line, ALWAYS]


# --- the settings key -----------------------------------------------------------


def test_init_writes_runs_dir_only_as_a_comment(here):
    text = render_default_settings()
    assert '\n# runs_dir = "uiprobe-runs"\n' in text
    assert "\nruns_dir" not in text
    path = write_settings(here, text)
    assert load_settings(path).runs_dir is None


def test_runs_dir_is_read(here):
    path = write_settings(here, with_runs_dir("runs/x"))
    assert load_settings(path).runs_dir == "runs/x"


@pytest.mark.parametrize(
    ("value", "read"),
    [
        ("runs/", "runs"),
        ("runs//", "runs"),
        ("/", "/"),
        ("//", "//"),
        ("///", "///"),
        (".", "."),
        ("runs/..", "runs/.."),
    ],
)
def test_trailing_separators_of_runs_dir_are_dropped(here, value, read):
    path = write_settings(here, with_runs_dir(value))
    assert load_settings(path).runs_dir == read


POSIX_ENDINGS = [
    ("/", "/"),
    ("//", "//"),
    ("///", "///"),
    ("/runs/", "/runs"),
    ("runs//", "runs"),
    ("runs\\", "runs\\"),  # a backslash is no separator here
]
WINDOWS_ENDINGS = [
    ("C:\\", "C:\\"),
    ("C:\\\\", "C:\\"),
    ("C:\\runs\\", "C:\\runs"),
    ("C:runs\\", "C:runs"),
    ("\\\\", "\\\\"),
    ("//", "//"),
    ("/\\/", "/\\/"),
    ("runs/\\", "runs"),
    ("\\\\server\\share\\", "\\\\server\\share\\"),
    ("\\\\server\\share\\runs\\", "\\\\server\\share\\runs"),
]


@pytest.mark.parametrize(("given", "kept"), POSIX_ENDINGS)
def test_trailing_separators_by_posix_rules(given, kept):
    strip = settings_module._without_trailing_separators
    assert strip(given, windows=False) == kept


@pytest.mark.parametrize(("given", "kept"), WINDOWS_ENDINGS)
def test_trailing_separators_by_windows_rules(given, kept):
    strip = settings_module._without_trailing_separators
    assert strip(given, windows=True, splitdrive=ntpath.splitdrive) == kept


POSIX_PARENTS = [
    ("/work/runs/new", "/work/runs"),
    ("/work/runs/new/", "/work/runs"),
    ("/work/runs/new//", "/work/runs"),
    ("/new/", "/"),
    ("//new/", "//"),
]
WINDOWS_PARENTS = [
    ("C:\\work\\runs\\new\\", "C:\\work\\runs"),
    ("C:\\work\\runs\\new/", "C:\\work\\runs"),
    ("C:\\new\\", "C:\\"),
    ("\\\\server\\share\\new\\", "\\\\server\\share\\"),
]


@pytest.mark.parametrize(("folder", "parent"), POSIX_PARENTS)
def test_the_run_folder_parent_by_posix_rules(folder, parent):
    found = crawl_dry._run_folder_parent(
        folder,
        windows=False,
        splitdrive=posixpath.splitdrive,
        dirname=posixpath.dirname,
    )
    assert found == parent


@pytest.mark.parametrize(("folder", "parent"), WINDOWS_PARENTS)
def test_the_run_folder_parent_by_windows_rules(folder, parent):
    found = crawl_dry._run_folder_parent(
        folder, windows=True, splitdrive=ntpath.splitdrive, dirname=ntpath.dirname
    )
    assert found == parent


@pytest.mark.usefixtures("android")
def test_an_out_with_a_trailing_separator_is_accepted(fake_adb, capsys, here):
    (here / "runs").mkdir()
    write_settings(here, settings_text(press=True))
    sep = os.sep
    code, _text, _err = crawl(
        capsys, fake_adb, *FAST, "--out", f"runs{sep}new{sep}", "--actions", "2"
    )
    assert code == 0
    assert (here / "runs" / "new" / "run.json").exists()


def test_the_ending_is_scanned_once():
    long = "a" + "/." * 200_000 + "/" * 200_000
    assert settings_module._folder_form_base(long) == "a"
    assert settings_module._without_trailing_separators("b" + "/" * 400_000) == "b"
    assert settings_module._without_trailing_separators("/" * 400_000) == "/" * 400_000


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("5", "runs_dir: must be a string (a folder path)"),
        ("true", "runs_dir: must be a string (a folder path)"),
        ('["runs"]', "runs_dir: must be a string (a folder path)"),
        ('""', "runs_dir: must not be empty"),
        ('"runs\\u0000x"', "runs_dir: must not hold a null character"),
        ('"runs/."', "runs_dir: must not end with \"/.\"; write 'runs'"),
        ('"runs/./"', "runs_dir: must not end with \"/.\"; write 'runs'"),
        ('"/."', 'runs_dir: must not end with "/."'),
    ],
)
def test_invalid_runs_dir_values_are_refused(here, value, message):
    text = render_default_settings().replace(
        '# runs_dir = "uiprobe-runs"\n', f"runs_dir = {value}\n"
    )
    path = write_settings(here, text)
    with pytest.raises(SettingsError) as caught:
        load_settings(path)
    assert str(caught.value) == f"{path}: {message}"


def refused_runs_dir(here: Path, value: str) -> str:
    """The error for `value`, written as a TOML literal string, without the path."""
    text = render_default_settings().replace(
        '# runs_dir = "uiprobe-runs"\n', f"runs_dir = '{value}'\n"
    )
    path = write_settings(here, text)
    with pytest.raises(SettingsError) as caught:
        load_settings(path)
    # The path may be shown escaped, so cut at the file's name.
    return str(caught.value).partition(f"{path.name}: ")[2]


@pytest.mark.parametrize("value", ["C:\\.", "c:/.", "C:\\.\\", "C:\\\\."])
def test_a_drive_root_gets_no_hint_on_windows(here, monkeypatch, value):
    # Without its ending it would be "C:", the current folder on that drive.
    monkeypatch.setattr(sys, "platform", "win32")
    assert refused_runs_dir(here, value) == 'runs_dir: must not end with "/."'


@pytest.mark.parametrize(
    ("platform", "value", "hint"),
    [
        ("win32", "C:\\runs\\.", r"'C:\\runs'"),
        ("win32", "C:runs/.", "'C:runs'"),
        ("linux", "C:/.", "'C:'"),  # an ordinary folder name on POSIX
    ],
)
def test_other_folders_keep_the_hint(here, monkeypatch, platform, value, hint):
    monkeypatch.setattr(sys, "platform", platform)
    assert refused_runs_dir(here, value) == (
        f'runs_dir: must not end with "/."; write {hint}'
    )


# --- naming the run folder only when it is this run's ----------------------------


@pytest.mark.usefixtures("android")
def test_a_folder_made_by_another_program_during_an_interrupt_is_not_named(
    fake_adb, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=True))
    out = here / "run"

    def interrupted_before_the_folder(*_args: object, **_kwargs: object) -> object:
        out.mkdir()  # another program, while the run had not made its own
        raise KeyboardInterrupt

    monkeypatch.setattr(crawl_press, "crawl_run", interrupted_before_the_folder)
    code, text, _err = crawl(capsys, fake_adb, "--out", str(out), "--json")
    assert code == 130
    error = error_of(text)
    assert error["message"] == "interrupted"
    assert "out" not in error.get("details", {})


@pytest.mark.usefixtures("android")
@pytest.mark.parametrize("ending", ["interrupt", "error"])
def test_a_folder_another_run_made_and_wrote_is_not_named(
    fake_adb, capsys, here, monkeypatch, ending
):
    # Two runs chose the same folder: the other one made it and wrote its
    # run-start.json; this one ended before it made its own.
    write_settings(here, settings_text(press=True))
    out = here / "run"

    def the_other_run_was_first(*_args: object, **_kwargs: object) -> object:
        out.mkdir()
        (out / "run-start.json").write_text("{}", encoding="utf-8")
        if ending == "interrupt":
            raise KeyboardInterrupt
        raise AdbError("the device went away")

    monkeypatch.setattr(crawl_press, "crawl_run", the_other_run_was_first)
    code, text, _err = crawl(capsys, fake_adb, "--out", str(out), "--json")
    assert code != 0
    assert "out" not in error_of(text).get("details", {})


@pytest.mark.usefixtures("android")
def test_a_child_file_collision_in_the_runs_own_folder_names_it(
    fake_adb, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=True))
    out = here / "run"

    def taken(self: runlog.RunWriter, _screen: object) -> bool:
        path = str(self.path / "screens" / "s-000000000000.json")
        error = FileExistsError(17, "File exists", path)
        msg = f"cannot create {path}: File exists"
        raise runlog.RunFolderError(msg, details={"path": path}) from error

    monkeypatch.setattr(runlog.RunWriter, "write_screen", taken)
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--out", str(out), "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert error["details"]["out"] == str(out)  # this run made it and wrote into it


@pytest.mark.usefixtures("android")
def test_a_partial_run_start_is_not_named(fake_adb, capsys, here, monkeypatch):
    # A full disk: the run made its folder but could not complete run-start.json.
    write_settings(here, settings_text(press=True))
    out = here / "run"

    def disk_full(_self: runlog.RunWriter, path: Path, text: str, **_kwargs: object):
        path.write_text(text[:5], encoding="utf-8")
        error = OSError(28, "No space left on device")
        msg = f"cannot complete {path}: No space left on device"
        raise runlog.RunFolderError(msg, details={"path": str(path)}) from error

    monkeypatch.setattr(runlog.RunWriter, "_write_new", disk_full)
    code, text, _err = crawl(capsys, fake_adb, *FAST, "--out", str(out), "--json")
    assert code == 1
    assert "out" not in error_of(text)["details"]
    assert (out / "run-start.json").exists()  # the partial file stays


# --- the package name ---------------------------------------------------------------


def test_a_str_subclass_cannot_change_the_package(fake_adb, android, here):
    (here / "runs").mkdir()
    write_settings(here, with_runs_dir("runs"))

    class Other(str):
        __slots__ = ()

        def __str__(self) -> str:
            return "com.other.app"

    args = _parse_args(
        ["--adb-server", fake_adb.address, "crawl", SHOP], cli._program()
    )
    args.package = Other(SHOP)
    setup = crawl_dry._crawl_policy(args)
    assert type(args.package) is str
    assert args.package == SHOP
    assert setup.out is not None
    assert Path(setup.out).name == NAME
    assert fake_adb.requests == []
    assert android.inputs == []


# --- a run folder named with trailing separators ------------------------------


@pytest.mark.parametrize("kind", ["file", "dangling link"])
@pytest.mark.parametrize("ending", ["/", "///"])
@pytest.mark.parametrize("from_file", [False, True])
def test_a_taken_name_with_trailing_separators_is_refused_before_the_device(
    fake_adb, android, capsys, here, connections, kind, ending, from_file
):
    write_settings(here, settings_text(press=from_file))
    taken = here / "taken"
    if kind == "file":
        taken.write_text("mine", encoding="utf-8")
    else:
        try:
            taken.symlink_to(here / "missing")
        except OSError:
            pytest.skip("this system cannot make a link here")
    switch = [] if from_file else ["--press"]
    out = str(taken) + ending
    code, text, _err = crawl(capsys, fake_adb, *switch, "--out", out, "--json")
    assert code == 1
    error = error_of(text)
    assert error["code"] == "run_folder_error"
    assert "already exists" in error["message"]
    assert "out" not in error["details"]
    assert fake_adb.requests == []
    assert connections == []
    assert android.inputs == []
    if kind == "file":
        assert taken.read_text(encoding="utf-8") == "mine"


def test_the_leaf_check_follows_windows_separators(here):
    taken = here / "taken"
    taken.write_text("mine", encoding="utf-8")
    with pytest.raises(runlog.RunFolderError, match="already exists"):
        crawl_dry._check_run_folder_leaf(
            str(taken) + "\\\\", windows=True, splitdrive=ntpath.splitdrive
        )
    # Under POSIX rules a backslash is part of the name, and nothing is there.
    crawl_dry._check_run_folder_leaf(str(taken) + "\\", windows=False)


# --- the ownership mark ---------------------------------------------------------


@pytest.mark.usefixtures("android")
def test_an_interrupt_while_the_writer_closes_names_the_folder(
    fake_adb, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=True))
    out = here / "run"

    def interrupted(_self: runlog.RunWriter) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(runlog.RunWriter, "close", interrupted)
    code, _text, err = crawl(
        capsys, fake_adb, *FAST, "--out", str(out), "--actions", "2", "--quiet"
    )
    assert code == 130
    assert (
        err == f"uicrawl: error: interrupted; the run so far is in {_shown(str(out))}\n"
    )


@pytest.mark.usefixtures("android")
def test_a_reused_interrupt_does_not_carry_the_folder_into_the_next_run(
    fake_adb, capsys, here, monkeypatch
):
    write_settings(here, settings_text(press=True))
    shared = KeyboardInterrupt()
    calls: list[str] = []

    def interrupted(_device: object, _package: str, out: str, **_kwargs: object):
        calls.append(out)
        if len(calls) == 1:  # the first run made its folder, as the crawl marks
            Path(out).mkdir()
            setattr(shared, "_uiprobe_own_run_folder", True)  # noqa: B010
        raise shared

    monkeypatch.setattr(crawl_press, "crawl_run", interrupted)
    first = here / "first"
    code, _text, err = crawl(capsys, fake_adb, "--out", str(first))
    assert code == 130
    assert _shown(str(first)) in err
    code, _text, err = crawl(capsys, fake_adb, "--out", str(here / "second"))
    assert code == 130
    assert err == "uicrawl: error: interrupted\n"


def test_an_error_that_refuses_the_mark_keeps_its_identity():
    class Strict(KeyboardInterrupt):
        def __setattr__(self, name: str, value: object) -> None:
            raise TypeError(name)

    error = Strict()
    crawl_driver._mark_own_run_folder(error)
    assert type(error) is Strict
    assert not hasattr(error, "_uiprobe_own_run_folder")
    assert crawl_press._made_by_this_run(error) is False
