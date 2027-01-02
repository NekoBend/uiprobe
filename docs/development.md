# Development

With [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
```

CI runs these checks and the tests on Linux and Windows with Python 3.12, 3.13, 3.14 and 3.15. It does the same with the free-threaded builds 3.14t and 3.15t, where failing tests give a warning only. On both systems it also builds the wheel with Python 3.12, installs it outside the checkout, imports `uiprobe` from the installed wheel and runs `uiprobe --help`. macOS is not tested in CI yet.

To change the version, change `version` in `pyproject.toml`, `__version__` in `src/uiprobe/__init__.py` and the version in the status line of `README.md` together, then run `uv lock`. `tests/test_version.py` fails when any of these differ, and CI fails when `uv.lock` is stale. adbwire has a version of its own.

The tests need no device and no adb. They use a fake adb server on a loopback port, and a guard makes any test that tries to reach another address or start another program fail. The guards and the fake adb server are in `tests/adbwire/conftest.py` and the modules next to it, which are copies from adbwire (see [adbwire](#adbwire)), and `tests/conftest.py` re-exports them for every other test. The guard allows only a launch of a program by absolute path under the test's temporary folder, with the single argument `start-server`, `ADB_MDNS=0` in its environment and no adb address variables. The start-server tests launch their fake adb under that rule on purpose and check how it was invoked. The one exception to that rule is the `local_sh` fixture, which only `tests/adbwire/test_network_guard.py` uses here (the tests of the exception itself; the tests of stateset run its vibrate script with it): while a test holds it, the guard also allows `/bin/sh -c SCRIPT`, where SCRIPT is exactly the script the test registered with `LocalShell.allow`, with an environment of `PATH` alone, set to the fixture's folder of stand-in commands under the test's temporary folder. The guard checks the script and the environment on both audit events of a launch, `subprocess.Popen` and `os.posix_spawn`. The start-server tests, the tests that run `/bin/sh`, and the other tests that use a fake adb shell script (in `tests/test_start_server.py` and `tests/adbwire/test_network_guard.py`) are skipped on Windows. For a stronger guarantee on Linux, run the tests inside a network namespace that has no route out:

```sh
uv sync
unshare -rn uv run --offline pytest
```

To make the test session refuse to start when the process still has a route out of the machine, set `UIPROBE_TEST_REQUIRE_OFFLINE=1`. The session then stops with a message unless every route in `/proc/net/route` and `/proc/net/ipv6_route` goes through the loopback interface:

```sh
UIPROBE_TEST_REQUIRE_OFFLINE=1 unshare -rn uv run --offline pytest
```

The network rules are in [network.md](network.md).

`tests/names_reader.py` reads the source and the tests with `ast` and works out which names of one package or module they use. `tests/test_adbwire_names_used.py` checks with it that every name of `adbwire` that uiprobe and its tests use is on the list of names that adbwire promises (`tests/adbwire/test_promised_names.py`, a copy of the list that adbwire keeps). `tests/test_clishared_names_used.py` checks that the tests that stand in for a program in another repository use only the names of `uiprobe._clishared` that uiprobe promises (`tests/test_clishared_promised_names.py`).

`tests/fake_device.py` is a fake Android device on the fake adb server. The tools that are built on uiprobe have copies of it, so it also answers requests that uiprobe never sends: input, an app start and stop, a vibration, the clipboard helper. `tests/test_fake_device.py` and `tests/test_fake_device_tools.py` test it. `tests/adbwire/offline_rules.py` is the original of copies in other repositories too.

## adbwire

`adbwire`, the adb transport and the pin, has a repository of its own, with its tests ([NekoBend/adbwire](https://github.com/NekoBend/adbwire)). `pyproject.toml` names the tag of the version that uiprobe uses, `uv.lock` holds the full id of its commit, and `uv sync` installs that commit from GitHub. Run `uv sync` also after switching to a branch that uses another version: the tests use the package that is installed.

`tests/adbwire/` holds the parts of adbwire's tests that the tests here need: the guards, the fake adb server, the scanners of `request_checks.py`, the list of the names that adbwire promises, and the tests of these parts. They are copies, and the first line of each names the file and the commit it comes from. Do not change a copy here: change the file in adbwire, then copy it. `tests/adbwire/offline_rules.py` is no copy; it is kept here.

To use a newer version of adbwire:

1. Write its tag (`v` and the version) in `dependencies` in `pyproject.toml`.
2. Run `uv lock` and `uv sync`. Compare the commit in `uv.lock` with the one that the tag names in the repository of adbwire.
3. Copy each file anew, from `tests/` at that commit there to `tests/adbwire/` here, and put the line with the new commit above it. `COPIES` in `tests/test_own_dependencies.py` lists them.

`tests/test_own_dependencies.py` fails when `pyproject.toml` and `uv.lock` do not name the same tag, when the first lines of the copies or the installed package do not name the commit in `uv.lock`, or when the installed files are not the ones that were installed with it. It cannot see whether the text of a copy is the one of that commit.

## The tools built on uiprobe

Three tools are built on uiprobe and have repositories of their own, with their tests: `stateset`, which starts and stops apps and makes a device vibrate ([NekoBend/stateset](https://github.com/NekoBend/stateset)), `uidrive`, which sends the input ([NekoBend/uidrive](https://github.com/NekoBend/uidrive)), and the crawler `uicrawl` ([NekoBend/uicrawl](https://github.com/NekoBend/uicrawl)). They depend on uiprobe, and nothing here may import them.

They also use names that are not public, such as those of `uiprobe._clishared`. `tests/test_clishared_promised_names.py` lists the names of that module that they may use, so look there before you change or remove a name that nothing here uses. For the other modules of uiprobe that they use, such as `uiprobe.device.readstate`, `uiprobe.device.screen`, `uiprobe.device.focus` and `uiprobe.inputwindows`, there is no such list. The table of exit codes in `uiprobe._clishared` holds the codes of the tools as well: every tool takes its numbers from that table.

## Layers

The modules of uiprobe sit in three layers, from the first to the last:

- base: uiprobe's error types. `adbwire`, the adb transport and the pin, is a dependency below all layers, and every module may import it.
- read: reads the device and the screen (uiprobe itself: the package, `uiprobe.device` and the read modules).
- above: the command line.

The rule: a module may import only its own layer or an earlier one. Every `import` and `from` statement counts, including relative ones, those inside a function and those used only for type checking. (Importing by name at run time, with `importlib`, is not allowed in the source at all; see `tests/test_offline_guard.py`.)

`tests/test_layers.py` holds the table and checks the rule. A new module must be added to it, or the test fails. uiprobe imports only `adbwire` and the standard library, so none of the tools built on it: a test checks that on the source tree, another with a cold `import uiprobe`, and another by loading the command line with the tools blocked.

No layer changes the device, with one exception: a dump makes a temporary folder on it, lets `uiautomator` write one file in that folder, and then tries to remove the file and the folder, also when `uiautomator` failed. When the device says that the folder could not be made, nothing is dumped and nothing is removed. `tests/data/requests.toml` lists every place in the source that sends something, as it stands there, with the reason why it is a read. `tests/test_read_only_requests.py` compares the list with the source, so write a row when you add or change a request. The row of that removal is the only one marked `changes = true`. The same test checks what arrives at the fake device, and `tests/test_pin_floor.py` that no module declares a request that changes the device.

The parts that every program shares are in `uiprobe._clishared`: the output, the usage errors, the device options, the run of one program and the exit code of every error code. The command lines of the tools import that one module of uiprobe's above layer, and no other.

| Layer | What it does | Modules |
| --- | --- | --- |
| base | `uiprobe.errors` holds the error types of uiprobe and re-exports those of `adbwire`. | `src/uiprobe/errors.py` |
| read | Reads the device and the screen: the package `uiprobe` and `uiprobe.device`, whose `Device` is read only. Sends only reads, apart from the dump's temporary folder with one XML file on the device, which it tries to remove. | `src/uiprobe/__init__.py`, `src/uiprobe/device/__init__.py`, `src/uiprobe/device/displays.py`, `src/uiprobe/device/focus.py`, `src/uiprobe/device/foreground.py`, `src/uiprobe/device/listing.py`, `src/uiprobe/device/parse.py`, `src/uiprobe/device/readdevice.py`, `src/uiprobe/device/reads.py`, `src/uiprobe/device/readstate.py`, `src/uiprobe/device/screen.py`, `src/uiprobe/inputwindows.py`, `src/uiprobe/model.py`, `src/uiprobe/packageuid.py`, `src/uiprobe/pngfile.py`, `src/uiprobe/windowdiag.py` |
| above | The command line, and the parts that the command lines of the tools share with it. | `src/uiprobe/_clishared.py`, `src/uiprobe/cli/__init__.py`, `src/uiprobe/cli/commands.py`, `src/uiprobe/cli/diagnose.py`, `src/uiprobe/cli/name.py`, `src/uiprobe/cli/parser.py` |

`uiprobe.Device` is the pin plus the read mixins. Its public methods send reads only: no input, no app start or stop, no clipboard change and no vibration. Its private transport can still carry any command. A tool adds mixins of its own to it, as stateset does for app starts and vibration and uidrive for the input, and can make one class of several devices, as uicrawl does.

The pin counts every shell request sent through `_shell` or `_shell_text` as one that changes the device unless it is marked as a read, and such a command that starts with an entry of the floor counts as changing even when marked. The floor is the fixed list in `adbwire.pin` (`_FIXED_FLOOR`: `input `, `monkey ` and `am `) plus the prefixes that each send mixin declares in its own class body (`_CHANGING_PREFIXES`; none here, as uiprobe sends reads only; stateset's vibrate mixin declares the start of its vibrate script). Both are checked at every such request, the declarations read from the device class's MRO at that moment (`_class_floor`), so a declaration adds to the floor and never removes from it, and nothing a class does when it is made or stores can take the fixed list away; `_PinMixin.__init_subclass__` only checks the declarations early (adbwire's own tests check this with a bare subclass of `_PinMixin`, `tests/test_pin_floor.py` with `uiprobe.Device` and made-up classes that send). A declaration must be a plain class attribute holding a tuple; other forms (a metaclass property, a descriptor) are not supported. A request sent with `_call` directly (here the `screencap` and `cat` reads) is not classified by the floor: its caller states `changing` itself.

## File access in the tests

The offline test guard is a review aid, not a defense against deliberate evasion (its known limits are listed in `tests/test_offline_guard.py`). It flags every reference in `src/uiprobe` to a name that can open or change a file, except the call sites on its allowlist. The rules in `tests/adbwire/offline_rules.py` can also allow a file one read-only `os.open(path, _READ_FLAGS)`, where the flags are a module constant that is checked by AST (only `O_RDONLY`, `O_NONBLOCK`, `O_CLOEXEC`, `O_NOCTTY`, `O_BINARY` and `O_NOINHERIT`, combined with `|`). No file here has one; the settings file's reader in uidrive does, and the tests of the rule use a small reader written out in the test.
