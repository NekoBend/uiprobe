# Development

With [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
```

CI runs these checks and the tests on Linux and Windows with Python 3.12, 3.13 and 3.14. On both systems it also builds the wheel with Python 3.12, installs it outside the checkout, imports `uiprobe` from the installed wheel and runs `uiprobe --help` and `stateset --help`. macOS is not tested in CI yet.

To change the version, change `version` in `pyproject.toml`, `__version__` in the `__init__.py` of each of the two packages under `src/` (`uiprobe` and `stateset`) and the version in the Status section of `README.md` together, then run `uv lock`. `tests/test_version.py` fails when any of these differ, and CI fails when `uv.lock` is stale. adbguest and adbwire have versions of their own.

The tests need no device and no adb. They use a fake adb server on a loopback port, and a guard makes any test that tries to reach another address or start another program fail. The guards and the fake adb server are in `tests/adbwire/conftest.py` and the modules next to it, which are copies from adbwire (see [adbguest and adbwire](#adbguest-and-adbwire)), and `tests/conftest.py` re-exports them for every other test. The guard allows only a launch of a program by absolute path under the test's temporary folder, with the single argument `start-server`, `ADB_MDNS=0` in its environment and no adb address variables. The start-server tests launch their fake adb under that rule on purpose and check how it was invoked. The one exception to that rule is the `local_sh` fixture, used by `tests/stateset/test_vibrate.py` (the shell test of `vibrate`) and `tests/adbwire/test_network_guard.py` (the tests of the exception itself): while a test holds it, the guard also allows `/bin/sh -c SCRIPT`, where SCRIPT is exactly the script the test registered with `LocalShell.allow` (the vibrate test first checks it against the typed-out request), with an environment of `PATH` alone, set to the fixture's folder of stand-in commands under the test's temporary folder. The guard checks the script and the environment on both audit events of a launch, `subprocess.Popen` and `os.posix_spawn`. The start-server tests, the tests that run `/bin/sh`, and the other tests that use a fake adb shell script (in `tests/test_start_server.py`, `tests/adbwire/test_network_guard.py` and `tests/stateset/launch/test_cli.py`) are skipped on Windows. For a stronger guarantee on Linux, run the tests inside a network namespace that has no route out:

```sh
uv sync
unshare -rn uv run --offline pytest
```

To make the test session refuse to start when the process still has a route out of the machine, set `UIPROBE_TEST_REQUIRE_OFFLINE=1`. The session then stops with a message unless every route in `/proc/net/route` and `/proc/net/ipv6_route` goes through the loopback interface:

```sh
UIPROBE_TEST_REQUIRE_OFFLINE=1 unshare -rn uv run --offline pytest
```

The network rules are in [network.md](network.md).

`tests/stateset/` holds the tests of `stateset` alone, which move with it to its own repository later.

`tests/names_reader.py` reads the source and the tests with `ast` and works out which names of one package the other packages use. Four checks are built on it: `tests/test_adbwire_names_used.py` and `tests/test_adbguest_names_used.py` check that every name of `adbwire` or `adbguest` that the other packages use is on the list of names that package promises (in `tests/adbwire/test_promised_names.py` and `tests/adbguest/test_promised_names.py`, copies of the lists that adbwire and adbguest keep), and `tests/test_clishared_names_used.py` does the same for `uiprobe._clishared`, which `stateset` uses. `tests/test_stateset_names_used.py` does the same for the names of `stateset` that the shared tests use (the list is in `tests/stateset/test_promised_names.py`); it also counts, place by place, the calls that may import `stateset` by a string. The lists also hold the names that `uidrive` and `uicrawl` use (see [uidrive and uicrawl](#uidrive-and-uicrawl)), so a name on them stays although nothing here uses it.

## adbguest and adbwire

Two packages that the tools use have a repository of their own, with their tests: `adbwire`, the adb transport and the pin ([NekoBend/adbwire](https://github.com/NekoBend/adbwire)), and `adbguest`, the helper that `uidrive type --via clipboard` places on a device ([NekoBend/adbguest](https://github.com/NekoBend/adbguest)). `pyproject.toml` names the full commit of each that uiprobe uses, and `uv sync` installs both from GitHub. Run `uv sync` also after switching to a branch that uses another commit: the tests use the packages that are installed.

`tests/adbwire/` holds the parts of adbwire's tests that the tests here need: the guards, the fake adb server, the scanners of `request_checks.py`, the list of the names that adbwire promises, and the tests of these parts. They are copies, and the first line of each names the file and the commit it comes from. None of them imports `adbguest`. Do not change a copy here: change the file in adbwire, then copy it. `tests/adbwire/offline_rules.py` is no copy; it is kept here.

`tests/adbguest/` holds, copied in the same way, the list of the names that adbguest promises. The rest of adbguest's tests are in its own repository only.

To use a newer commit of one of them, here adbwire:

1. Write its full id in `dependencies` in `pyproject.toml`, and its version in the comment there.
2. Run `uv lock` and `uv sync`.
3. Copy each file anew, from `tests/` there to `tests/adbwire/` here, and put the line with the new commit above it. `COPIES` in `tests/test_own_dependencies.py` lists them.

`tests/test_own_dependencies.py` fails when `pyproject.toml`, `uv.lock`, the first lines of the copies and the installed package do not name the same commit, or when the installed files are not the ones that were installed with it. It cannot see whether the text of a copy is the one of that commit.

## uidrive and uicrawl

Two tools are built on uiprobe and `stateset` and have repositories of their own, with their tests: `uidrive`, which sends the input ([NekoBend/uidrive](https://github.com/NekoBend/uidrive)), and the crawler `uicrawl`, which is built on `uidrive` too ([NekoBend/uicrawl](https://github.com/NekoBend/uicrawl)). Both depend on uiprobe, and nothing here may import them. They also use names that are not public, such as those of `uiprobe._clishared`. The lists of promised names under `tests/` hold those of `uiprobe._clishared` and `stateset`, so look there before you change or remove a name that nothing here uses. For the other modules of uiprobe that the two use, such as `uiprobe.device.readstate`, `uiprobe.inputwindows` and `uiprobe.device.focus`, there is no such list. The table of exit codes in `uiprobe._clishared` holds the codes of both as well: every tool takes its numbers from that table.

## Layers

The modules of uiprobe and `stateset` sit in four layers, from the first to the last:

- base: uiprobe's error types. `adbwire`, the adb transport and the pin, is a dependency below all layers, and every package may import it. `adbguest`, the helper placed on a device, is a dependency for the send and above layers only.
- read: reads the device and the screen (uiprobe itself: the package, `uiprobe.device` and the read modules).
- send: changes the device (the `stateset` package, which holds the app start and stop, the vibration and putting text on the device clipboard and clearing it).
- above: the command lines.

The rule: a module may import only its own layer or an earlier one. Every `import` and `from` statement counts, including relative ones, those inside a function and those used only for type checking. (Importing by name at run time, with `importlib`, is not allowed in the source at all; see `tests/test_offline_guard.py`.)

`tests/test_layers.py` holds the table and checks the rule. A new module must be added to it, or the test fails. Between the packages: uiprobe imports only `adbwire` and the standard library, so `import uiprobe` loads no module of `stateset` or `adbguest`; a test checks that on the source tree and with a cold import. `stateset` may import `adbwire`, `adbguest`, the standard library and the base and read layers of uiprobe, and nothing above. Tests check that rule on the source tree and by loading every module of `stateset` with the modules it must not import blocked. No module may import `uidrive` or `uicrawl`, which are built on these packages; a test checks that on the source tree. Each program has its own command line in its own package: `uiprobe.cli` and `stateset.cli`, both in the above layer. The parts they share are in `uiprobe._clishared` (the output, the usage errors, the device options, the run of one program and the exit code of every error code), which each of them imports; `stateset.cli` may import that one module of uiprobe's above layer, and no other. No module imports another tool's command line; a test checks that on the source tree (also for `from stateset import cli`), and another by loading each command line with the other blocked, as a module and as the `cli` name of its package. The paste route of `uidrive type --via clipboard` is split across two packages: `stateset/clipboard.py` puts the text on the device clipboard and clears it (the helper's push, its run, the text on its input, the clear, the removal of the jar and the report of what may remain), and `uidrive`, in its own repository, checks the field, presses the paste key, checks the result, and calls the stateset methods; its mixin is built on stateset's, and a test pins which methods stateset's side holds.

| Layer | What it does | Modules |
| --- | --- | --- |
| base | `uiprobe.errors` holds the error types of uiprobe and re-exports those of `adbwire`. | `src/uiprobe/errors.py` |
| read | Reads the device and the screen: the package `uiprobe` and `uiprobe.device`, whose `Device` is read only. Sends only reads, apart from the dump's temporary XML file on the device, which it tries to remove. | `src/uiprobe/__init__.py`, `src/uiprobe/device/__init__.py`, `src/uiprobe/device/displays.py`, `src/uiprobe/device/focus.py`, `src/uiprobe/device/foreground.py`, `src/uiprobe/device/listing.py`, `src/uiprobe/device/parse.py`, `src/uiprobe/device/readdevice.py`, `src/uiprobe/device/reads.py`, `src/uiprobe/device/readstate.py`, `src/uiprobe/device/screen.py`, `src/uiprobe/inputwindows.py`, `src/uiprobe/model.py`, `src/uiprobe/packageuid.py`, `src/uiprobe/pngfile.py`, `src/uiprobe/windowdiag.py` |
| send | Changes the device. The `stateset` package holds the app start and stop (`launch`, `stop_app`), the vibration, putting text on the device clipboard and clearing it through the helper, and `stateset.Device`. | `src/stateset/__init__.py`, `src/stateset/apps.py`, `src/stateset/clipboard.py`, `src/stateset/device.py`, `src/stateset/launch.py`, `src/stateset/state.py`, `src/stateset/vibrate.py` |
| above | The command lines, and the parts they share. | `src/stateset/cli/__init__.py`, `src/stateset/cli/commands.py`, `src/stateset/cli/parser.py`, `src/uiprobe/_clishared.py`, `src/uiprobe/cli/__init__.py`, `src/uiprobe/cli/commands.py`, `src/uiprobe/cli/diagnose.py`, `src/uiprobe/cli/name.py`, `src/uiprobe/cli/parser.py` |

`uiprobe.Device` is the pin plus the read mixins. Its public methods send reads only: no input, no app start or stop, no clipboard change and no vibration. Its private transport can still carry any command. `stateset.Device` is `uiprobe.Device` plus the app and vibration mixins. A tool can add mixins of its own in the same way, as uidrive does for the input, and make one class of several devices, as uicrawl does.

The pin counts every shell request sent through `_shell` or `_shell_text` as one that changes the device unless it is marked as a read, and such a command that starts with an entry of the floor counts as changing even when marked. The floor is the fixed list in `adbwire.pin` (`_FIXED_FLOOR`: `input `, `monkey ` and `am `) plus the prefixes that each send mixin declares in its own class body (`_CHANGING_PREFIXES`; stateset's vibrate mixin declares the start of its vibrate script, `stateset.vibrate._SCRIPT_START`, so adbwire holds no script of another package). Both are checked at every such request, the declarations read from the device class's MRO at that moment (`_class_floor`), so a declaration adds to the floor and never removes from it, and nothing a class does when it is made or stores can take the fixed list away; `_PinMixin.__init_subclass__` only checks the declarations early (adbwire's own tests check this with a bare subclass of `_PinMixin`, `tests/test_pin_floor.py` with the tools' device classes). A declaration must be a plain class attribute holding a tuple; other forms (a metaclass property, a descriptor) are not supported. A request sent with `_call` directly (the `screencap` and `cat` reads, the clipboard helper) is not classified by the floor: its caller states `changing` itself.

## File access in the tests

The offline test guard is a review aid, not a defense against deliberate evasion (its known limits are listed in `tests/test_offline_guard.py`). It flags every reference in `src/uiprobe` and `src/stateset` to a name that can open or change a file, except the call sites on its allowlist. The rules in `tests/adbwire/offline_rules.py` can also allow a file one read-only `os.open(path, _READ_FLAGS)`, where the flags are a module constant that is checked by AST (only `O_RDONLY`, `O_NONBLOCK`, `O_CLOEXEC`, `O_NOCTTY`, `O_BINARY` and `O_NOINHERIT`, combined with `|`). No file here has one; the settings file's reader in uidrive does, and the tests of the rule use a small reader written out in the test.
