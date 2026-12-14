"""``uicrawl crawl``, ``init`` and ``tree`` act exactly as the uiprobe commands.

Each case runs the same arguments twice, once as ``uiprobe`` and once as
``uicrawl``, each time on a fresh fake adb server and device and in a fresh
working folder, and compares stdout, stderr, the exit code, the commands, the
whole request log (transport selection included), the bytes on the wire, the
files pushed, the inputs the device took and every file that the command
wrote in the working folder (the settings file, a run folder, a page). The
random name of the dump file is replaced by a fixed one. The wall clock is
frozen in both runs: the run folder records the time of each step, a run is
named by the time it starts and a dump records one (the places that read the
wall clock for these commands are `uicrawl.runlog`, `uiprobe.cli.crawl_dry` and
`uiprobe.device.reads`).
"""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime, tzinfo
from typing import TYPE_CHECKING, Self

import pytest

from tests.crawl_driver.helpers import SCREENS, SERIAL, SHOP, TRANSPORT
from tests.fake_adb_server import FakeAdbServer
from tests.fake_device import FakeAndroid
from uicrawl import runlog
from uicrawl.settings import SETTINGS_FILE, render_default_settings
from uiprobe import __version__, cli
from uiprobe.cli import crawl_dry, crawl_press
from uiprobe.device import reads

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from uiprobe.cli.parser import _Parser

Result = tuple[int, str, str, list[tuple[str, str]], list[str]]
Trace = tuple[list[str], bytes, list[tuple[str, str, int, bytes, tuple[int, ...]]]]
Files = dict[str, bytes]


class FrozenDatetime(datetime):
    """The wall clock the commands print or record, always one value."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(2026, 12, 14, 9, 0, 0, tzinfo=UTC).astimezone(tz)


def anonymous(text: str) -> str:
    """Replace the random name of the dump file."""
    return re.sub(r"uiprobe-[0-9a-f]{16}", "uiprobe-<id>", text)


def snapshot(folder: Path) -> Files:
    """Return every file under `folder` by relative name, with its bytes."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _frozen_clock_and_no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runlog, "datetime", FrozenDatetime)
    monkeypatch.setattr(crawl_dry, "datetime", FrozenDatetime)
    monkeypatch.setattr(reads, "datetime", FrozenDatetime)
    # The pause after each action is a real sleep that the comparison does
    # not need.
    monkeypatch.setattr(
        crawl_press,
        "_press_settle",
        lambda args: 0.0 if args.settle is None else args.settle,
    )


def run_as(
    build: Callable[[], _Parser],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    where: Path,
    argv: list[str],
    *,
    seed: Files | None = None,
    settings: bool = True,
    settings_text: str | None = None,
    adb: bool | None = None,
) -> tuple[Result, Trace, Files]:
    """Run `argv` with the parser of one program on a fresh fake device.

    The working folder is `where`, with the default settings file in it unless
    `settings` is False (or the text `settings_text`), and the files of `seed`
    (a saved run folder). `init` and `tree` take no device option, so they are
    run without ``--adb-server`` unless `adb` says so.
    """
    where.mkdir(parents=True)
    monkeypatch.chdir(where)
    if settings:
        text = render_default_settings() if settings_text is None else settings_text
        (where / SETTINGS_FILE).write_text(text, encoding="utf-8")
    for name, data in (seed or {}).items():
        target = where / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    before = snapshot(where)
    with FakeAdbServer() as server:
        android = FakeAndroid(
            server, SERIAL, SCREENS, start="home", transport_id=TRANSPORT, wheel=True
        )
        with_device = argv[0] not in {"init", "tree"} if adb is None else adb
        device_options = ["--adb-server", server.address] if with_device else []
        code = cli._run([*device_options, *argv], build)
        commands = [(kind, anonymous(command)) for _, kind, command in server.commands]
        trace: Trace = (
            [anonymous(request) for request in server.requests],
            re.sub(rb"uiprobe-[0-9a-f]{16}", b"uiprobe-<id>", b"".join(server.wire)),
            [
                (push.serial, push.path, push.mode, push.data, push.chunks)
                for push in server.pushes
            ],
        )
        assert not server.protocol_errors, server.protocol_errors
        assert not server.handler_errors, server.handler_errors
        assert not server.unexpected, server.unexpected
        inputs = [repr(item) for item in android.inputs]
    captured = capsys.readouterr()
    after = snapshot(where)
    # The working folder differs between the two runs, and a run prints the
    # absolute path of its folder: name it the same, as the path is written
    # (on Windows with backslashes, or escaped in JSON, or with slashes).
    spellings = {
        str(where),
        json.dumps(str(where))[1:-1],
        where.as_posix(),
        json.dumps(where.as_posix())[1:-1],
    }

    def named(text: str) -> str:
        for spelling in sorted(spellings, key=len, reverse=True):
            text = text.replace(spelling, "<cwd>")
        return text

    written = {
        name: named(data.decode("utf-8", "surrogateescape")).encode(
            "utf-8", "surrogateescape"
        )
        for name, data in after.items()
        if before.get(name) != data
    }
    out = named(captured.out)
    err = named(captured.err)
    return (code, out, err, commands, inputs), trace, written


def both(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argv: list[str],
    *,
    seed: Files | None = None,
    settings: bool = True,
    settings_text: str | None = None,
    adb: bool | None = None,
) -> tuple[Result, Files]:
    """Return the result of `argv` as uicrawl, after checking it equals uiprobe's."""
    first = run_as(
        cli._build_parser,
        capsys,
        monkeypatch,
        tmp_path / "uiprobe",
        argv,
        seed=seed,
        settings=settings,
        settings_text=settings_text,
        adb=adb,
    )
    second = run_as(
        cli._build_uicrawl_parser,
        capsys,
        monkeypatch,
        tmp_path / "uicrawl",
        argv,
        seed=seed,
        settings=settings,
        settings_text=settings_text,
        adb=adb,
    )
    assert second[1] == first[1]
    assert second[0] == first[0]
    assert second[2] == first[2]
    return second[0], second[2]


def error_code(out: str) -> str:
    payload = json.loads(out)
    assert payload["schema"] == "uiprobe.error/1"
    return payload["error"]["code"]


def a_saved_run(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Files:
    """Return the files of one pressing run, under the folder name ``run``."""
    result, written = both(
        capsys,
        monkeypatch,
        tmp_path / "source",
        ["crawl", SHOP, "--press", "--out", "run", "--quiet"],
    )
    assert result[0] == 0, result
    assert "run/run.json" in written
    return {name: data for name, data in written.items() if name.startswith("run/")}


# --- crawl: the preview ---


def test_crawl_preview(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, inputs), written = both(
        capsys, monkeypatch, tmp_path, ["crawl", SHOP]
    )
    assert (code, err) == (0, "")
    assert out
    assert commands
    assert inputs == []
    assert written == {}


def test_crawl_preview_json(capsys, monkeypatch, tmp_path):
    (code, out, err, *_), _ = both(
        capsys, monkeypatch, tmp_path, ["crawl", SHOP, "--json"]
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["schema"] == "uiprobe.crawl_preview/1"


def test_crawl_dry_run_with_options(capsys, monkeypatch, tmp_path):
    (code, out, err, *_), _ = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["crawl", SHOP, "--dry-run", "--deny", "Help", "--tap-unlabeled"],
    )
    assert (code, err) == (0, "")
    assert out


def test_crawl_without_a_settings_file_stops(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = both(
        capsys, monkeypatch, tmp_path, ["crawl", SHOP], settings=False
    )
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_crawl_with_a_config_that_is_missing(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = both(
        capsys, monkeypatch, tmp_path, ["crawl", SHOP, "--config", "nope.toml"]
    )
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


# --- crawl: pressing ---


def test_crawl_press(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, inputs), written = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["crawl", SHOP, "--press", "--out", "run", "--quiet"],
    )
    assert (code, err) == (0, "")
    assert out.startswith(f"pressing on {SERIAL} (emulator): {SHOP}\n")
    assert commands
    assert any("tap" in item for item in inputs)
    # The run folder, byte for byte.
    assert {"run/run-start.json", "run/run.json"} <= set(written)


def test_crawl_press_json_with_limits(capsys, monkeypatch, tmp_path):
    (code, out, err, *_), written = both(
        capsys,
        monkeypatch,
        tmp_path,
        [
            "crawl",
            SHOP,
            "--press",
            "--out",
            "run",
            "--actions",
            "4",
            "--back-on-other-screens",
            "--no-restart",
            "--screenshots",
            "--json",
        ],
    )
    assert code == 0
    assert err.splitlines()[0] == f"pressing on {SERIAL} (emulator): {SHOP}"
    assert json.loads(out)["schema"] == "uiprobe.crawl_run/1"
    assert "run/run.json" in written


def test_crawl_press_into_the_runs_folder_of_the_settings_file(
    capsys, monkeypatch, tmp_path
):
    text = render_default_settings()
    assert text.count('# runs_dir = "uiprobe-runs"') == 1
    text = text.replace('# runs_dir = "uiprobe-runs"', 'runs_dir = "runs"')
    (code, out, err, *_), written = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["crawl", SHOP, "--press", "--quiet"],
        seed={"runs/.keep": b""},
        settings_text=text,
    )
    assert (code, err) == (0, "")
    # The folder is named by the (frozen) time at the local zone.
    named = re.search(
        rf"run folder: (runs/{SHOP}-\d{{8}}-\d{{6}}) \(runs_dir in {SETTINGS_FILE}\)",
        out.replace("\\", "/"),
    )
    assert named is not None, out
    assert f"{named[1]}/run.json" in written


def test_crawl_press_refuses_a_run_folder_that_exists(capsys, monkeypatch, tmp_path):
    seed = {"run/old.txt": b"x"}
    (code, out, err, commands, _), _ = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["crawl", SHOP, "--press", "--out", "run"],
        seed=seed,
    )
    assert (code, out) == (1, "")
    assert err.startswith("uiprobe: error: cannot make the run folder run")
    assert commands == []


def test_crawl_press_options_without_press_are_refused(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = both(
        capsys, monkeypatch, tmp_path, ["crawl", SHOP, "--actions", "3"]
    )
    assert (code, out) == (2, "")
    assert "is used only when the crawl presses" in err
    assert commands == []


def test_crawl_press_and_dry_run_together_are_refused(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["crawl", SHOP, "--press", "--dry-run", "--out", "run", "--json"],
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert commands == []


# --- init ---


def test_init_creates_the_settings_file(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), written = both(
        capsys, monkeypatch, tmp_path, ["init"], settings=False
    )
    assert (code, err) == (0, "")
    assert out
    assert commands == []
    assert written[SETTINGS_FILE].decode("utf-8") == render_default_settings()


def test_init_with_a_path_json(capsys, monkeypatch, tmp_path):
    (code, out, err, *_), written = both(
        capsys, monkeypatch, tmp_path, ["init", "rules.toml", "--json"], settings=False
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["schema"] == "uiprobe.init/1"
    assert "rules.toml" in written


def test_init_never_overwrites(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), written = both(
        capsys, monkeypatch, tmp_path, ["init"]
    )
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []
    assert written == {}


def test_init_json_error(capsys, monkeypatch, tmp_path):
    (code, out, err, *_), _ = both(capsys, monkeypatch, tmp_path, ["init", "--json"])
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"


def test_init_in_a_missing_folder(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), written = both(
        capsys, monkeypatch, tmp_path, ["init", "nope/rules.toml"], settings=False
    )
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []
    assert written == {}


def test_init_refuses_a_device_option(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), written = both(
        capsys,
        monkeypatch,
        tmp_path,
        ["--adb-server", "127.0.0.1:1", "init"],
        settings=False,
        adb=False,
    )
    assert (code, out) == (2, "")
    assert err == (
        "uiprobe: error: init takes no device options"
        " (-s, --adb, --adb-server, --no-start-server)\n"
    )
    assert commands == []
    assert written == {}


# --- tree ---


def test_tree_of_a_saved_run(capsys, monkeypatch, tmp_path):
    seed = a_saved_run(capsys, monkeypatch, tmp_path)
    (code, out, err, commands, _), written = both(
        capsys, monkeypatch, tmp_path / "t1", ["tree", "run"], seed=seed
    )
    assert (code, err) == (0, "")
    assert out
    assert commands == []
    assert written == {}


def test_tree_with_ids_and_reasons(capsys, monkeypatch, tmp_path):
    seed = a_saved_run(capsys, monkeypatch, tmp_path)
    (code, out, err, *_), _ = both(
        capsys,
        monkeypatch,
        tmp_path / "t2",
        ["tree", "run", "--ids", "--why"],
        seed=seed,
    )
    assert (code, err) == (0, "")
    assert out


def test_tree_json(capsys, monkeypatch, tmp_path):
    seed = a_saved_run(capsys, monkeypatch, tmp_path)
    (code, out, err, *_), _ = both(
        capsys, monkeypatch, tmp_path / "t3", ["tree", "run", "--json"], seed=seed
    )
    assert (code, err) == (0, "")
    assert json.loads(out)["schema"] == "uiprobe.crawl_tree/1"


def test_tree_html(capsys, monkeypatch, tmp_path):
    seed = a_saved_run(capsys, monkeypatch, tmp_path)
    (code, _, err, commands, _), written = both(
        capsys,
        monkeypatch,
        tmp_path / "t4",
        ["tree", "run", "--html", "out.html"],
        seed=seed,
    )
    assert (code, err) == (0, "")
    assert commands == []
    assert written["out.html"].startswith(b"<!DOCTYPE html>")


def test_tree_of_a_folder_that_is_missing(capsys, monkeypatch, tmp_path):
    (code, out, err, commands, _), _ = both(
        capsys, monkeypatch, tmp_path, ["tree", "nowhere"]
    )
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []


def test_tree_html_with_json_is_refused(capsys, monkeypatch, tmp_path):
    seed = a_saved_run(capsys, monkeypatch, tmp_path)
    (code, out, err, *_), written = both(
        capsys,
        monkeypatch,
        tmp_path / "t5",
        ["tree", "run", "--html", "out.html", "--json"],
        seed=seed,
    )
    assert (code, err) == (2, "")
    assert error_code(out) == "usage_error"
    assert written == {}


# --- usage errors ---


@pytest.mark.parametrize(
    "argv",
    [
        ["crawl"],
        ["tree"],
        ["init", "a", "b"],
        ["crawl", SHOP, "--bogus"],
        ["tree", "run", "--bogus"],
        ["crawl", SHOP, "--actions", "x", "--press", "--out", "run"],
    ],
)
def test_a_usage_error_sends_nothing(capsys, monkeypatch, tmp_path, argv):
    (code, out, err, commands, _), written = both(capsys, monkeypatch, tmp_path, argv)
    assert (code, out) == (2, "")
    assert err.startswith("uiprobe: error: ")
    assert commands == []
    assert written == {}


# --- the program itself ---


def test_help_lists_only_the_three_commands(capsys):
    assert cli._run(["--help"], cli._build_uicrawl_parser) == 0
    out = capsys.readouterr().out
    assert out.startswith("usage: uicrawl ")
    for name in ("crawl", "init", "tree"):
        assert f"\n    {name} " in out
    for name in (
        "tap",
        "swipe",
        "key",
        "type",
        "launch",
        "vibrate",
        "dump",
        "find",
        "devices",
        "screenshot",
        "diagnose",
    ):
        assert f"\n    {name} " not in out


def test_the_command_help_is_the_one_of_uiprobe(capsys):
    for command in ("crawl", "init", "tree"):
        assert cli._run([command, "--help"], cli._build_uicrawl_parser) == 0
        uicrawl = capsys.readouterr().out
        assert cli.run([command, "--help"]) == 0
        uiprobe = capsys.readouterr().out
        # The usage lines wrap at another width for the longer program name.
        uicrawl = uicrawl.replace("usage: uicrawl ", "usage: uiprobe ")
        assert " ".join(uicrawl.split()) == " ".join(uiprobe.split())


def test_version_names_the_program(capsys):
    assert cli._run(["--version"], cli._build_uicrawl_parser) == 0
    assert capsys.readouterr().out == f"uicrawl {__version__}\n"


@pytest.mark.parametrize(
    "word",
    [
        *("tap", "swipe", "key", "type", "launch", "vibrate"),
        *("dump", "find", "devices", "diagnose", "screenshot"),
    ],
)
def test_another_command_is_an_invalid_choice(capsys, word):
    code = cli._run([word], cli._build_uicrawl_parser)
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    # The wording of argparse's message differs between Python versions (the
    # choices are quoted from 3.13 on), so check the parts that matter.
    assert captured.err.startswith(
        f"uiprobe: error: argument COMMAND: invalid choice: {word!r}"
    )
    for allowed in ("crawl", "init", "tree"):
        assert allowed in captured.err
    assert captured.err.count("\n") == 1


def test_no_command_is_a_usage_error(capsys):
    code = cli._run([], cli._build_uicrawl_parser)
    captured = capsys.readouterr()
    assert (code, captured.out) == (2, "")
    assert captured.err.startswith("uiprobe: error: ")


def test_the_entry_point_runs_the_uicrawl_parser(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["uicrawl", "dump"])
    with pytest.raises(SystemExit) as info:
        cli.uicrawl_main()
    assert info.value.code == 2
    assert "invalid choice: 'dump'" in capsys.readouterr().err
