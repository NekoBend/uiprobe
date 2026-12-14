# Development

With [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest
```

CI runs these checks and the tests on Linux and Windows with Python 3.12, 3.13 and 3.14. On both systems it also builds the wheel with Python 3.12, installs it outside the checkout, imports `uiprobe` from the installed wheel and runs `uiprobe --help`, `stateset --help` and `uidrive --help`. macOS is not tested in CI yet.

To change the version, change `version` in `pyproject.toml`, `__version__` in `src/uiprobe/__init__.py` and the version in the Status section of `README.md` together, then run `uv lock`. `tests/test_version.py` fails when the first three differ, and CI fails when `uv.lock` is stale.

The tests need no device and no adb. They use a fake adb server on a loopback port, and a guard makes any test that tries to reach another address or start another program fail. The guard allows only a launch of a program by absolute path under the test's temporary folder, with the single argument `start-server`, `ADB_MDNS=0` in its environment and no adb address variables. The start-server tests launch their fake adb under that rule on purpose and check how it was invoked. The one exception to that rule is the `local_sh` fixture, used by `tests/device/test_vibrate.py` (the shell test of `vibrate`) and `tests/test_network_guard.py` (the tests of the exception itself): while a test holds it, the guard also allows `/bin/sh -c SCRIPT`, where SCRIPT is exactly the script the test registered with `LocalShell.allow` (the vibrate test first checks it against the typed-out request), with an environment of `PATH` alone, set to the fixture's folder of stand-in commands under the test's temporary folder. The guard checks the script and the environment on both audit events of a launch, `subprocess.Popen` and `os.posix_spawn`. The start-server tests, the tests that run `/bin/sh`, and the other tests that use a fake adb shell script (in `tests/test_start_server.py`, `tests/adbwire/test_adb.py` and `tests/test_network_guard.py`) are skipped on Windows. For a stronger guarantee on Linux, run the tests inside a network namespace that has no route out:

```sh
uv sync
unshare -rn uv run --offline pytest
```

To make the test session refuse to start when the process still has a route out of the machine, set `UIPROBE_TEST_REQUIRE_OFFLINE=1`. The session then stops with a message unless every route in `/proc/net/route` and `/proc/net/ipv6_route` goes through the loopback interface:

```sh
UIPROBE_TEST_REQUIRE_OFFLINE=1 unshare -rn uv run --offline pytest
```

The network rules are in [network.md](network.md).

## Layers

The modules of uiprobe, `adbwire`, `adbguest`, `stateset` and `uidrive` sit in four layers, from the first to the last:

- base: the adb transport and the pin (the `adbwire` package, and the modules of uiprobe that re-export from it).
- read: reads the device and the screen.
- send: changes the device (the `adbguest` package, which holds the helpers that uiprobe places on a device, the `stateset` package, which holds the app start and stop, the vibration and putting text on the device clipboard and clearing it, the `uidrive` package, which holds the input (taps, swipes, scrolls, keys, typed text and the paste key of the paste route), and the send modules of uiprobe).
- above: the crawl, the CLI and the rest.

The rule: a module may import only its own layer or an earlier one. Every `import` and `from` statement counts, including relative ones, those inside a function and those used only for type checking. (Importing by name at run time, with `importlib`, is not allowed in the source at all; see `tests/test_offline_guard.py`.)

`tests/test_layers.py` holds the table and checks the rule. A new module must be added to it, or the test fails. `adbwire` must import nothing from uiprobe, and a test checks that on the source tree and by importing every module of it without uiprobe. `adbguest` sits above `adbwire`: it must import nothing from uiprobe and nothing but `adbwire` and the standard library, and the same two tests check it. The send layer of uiprobe may import it. `stateset` is a package of its own in the send layer: it may import `adbwire`, `adbguest`, the standard library and the base and read layers of uiprobe, and it must import no send module of uiprobe (`input`, `gestures`, `keys`, `text`, `clipboard`, `sendstate`), no `uidrive` and nothing above. A test checks that on the source tree and by loading every module of it with those modules blocked. `uidrive` is a package of its own in the send layer too: it may import `adbwire`, `adbguest`, `stateset`, the standard library and the base and read layers of uiprobe, and it must import no send module of uiprobe (the old paths of its own modules included) and nothing above; the same two tests check it. uiprobe's `Device` is above both and still builds all its mixins. The paste route is split across the two: `stateset/clipboard.py` puts the text on the device clipboard and clears it (the helper's push, its run, the text on its input, the clear, the removal of the jar and the report of what may remain), and `uidrive/clipboard.py` (the input side) checks the field, presses the paste key, checks the result, and calls the stateset methods; its mixin is built on stateset's, and a test pins which methods each side holds.

| Layer | What it does | Modules |
| --- | --- | --- |
| base | The adb transport and the pin: the `adbwire` package. The modules of uiprobe in this layer re-export from it for now, apart from `errors`, which also holds the errors that are not about the transport. | `src/adbwire/__init__.py`, `src/adbwire/_json.py`, `src/adbwire/adb.py`, `src/adbwire/errors.py`, `src/adbwire/failure.py`, `src/adbwire/packagename.py`, `src/adbwire/pin.py`, `src/adbwire/select.py`, `src/adbwire/state.py`, `src/uiprobe/_json.py`, `src/uiprobe/adb.py`, `src/uiprobe/device/failure.py`, `src/uiprobe/device/pin.py`, `src/uiprobe/device/select.py`, `src/uiprobe/device/state.py`, `src/uiprobe/errors.py`, `src/uiprobe/packagename.py` |
| read | Reads the device and the screen. Sends only reads, apart from the dump's temporary XML file on the device, which it tries to remove. | `src/uiprobe/device/displays.py`, `src/uiprobe/device/focus.py`, `src/uiprobe/device/foreground.py`, `src/uiprobe/device/parse.py`, `src/uiprobe/device/readdevice.py`, `src/uiprobe/device/reads.py`, `src/uiprobe/device/readstate.py`, `src/uiprobe/device/screen.py`, `src/uiprobe/inputwindows.py`, `src/uiprobe/model.py`, `src/uiprobe/packageuid.py`, `src/uiprobe/pngfile.py`, `src/uiprobe/windowdiag.py` |
| send | Changes the device. The `adbguest` package holds the builder of the clipboard helper; `uiprobe.clipjar` re-exports it for now. The `stateset` package holds the app start and stop (`launch`, `stop_app`), the vibration, and putting text on the device clipboard and clearing it through the helper; `uiprobe.device.apps`, `uiprobe.device.launch` and `uiprobe.device.vibrate` re-export it for now, and `uiprobe.device.clipboard` still offers the names that moved. The `uidrive` package holds the input: taps, swipes, scrolls, keys and typed text (`input`, `gestures`, `keys`, `text`), the part of the settings file that `key` uses (`keyrules`: the key names, the built-in lists of refused keys and prefixes, and the warnings for `[keys] remove`), the paste key and the checks of `Device.paste_text` (`clipboard`) and what the send mixins declare for the type checker (`sendstate`); `uiprobe.device.input`, `gestures`, `keys`, `text`, `sendstate` and `clipboard` re-export it for now. | `src/adbguest/__init__.py`, `src/adbguest/clipjar.py`, `src/stateset/__init__.py`, `src/stateset/apps.py`, `src/stateset/clipboard.py`, `src/stateset/launch.py`, `src/stateset/state.py`, `src/stateset/vibrate.py`, `src/uidrive/__init__.py`, `src/uidrive/clipboard.py`, `src/uidrive/gestures.py`, `src/uidrive/input.py`, `src/uidrive/keyrules.py`, `src/uidrive/keys.py`, `src/uidrive/sendstate.py`, `src/uidrive/text.py`, `src/uiprobe/clipjar.py`, `src/uiprobe/device/apps.py`, `src/uiprobe/device/clipboard.py`, `src/uiprobe/device/gestures.py`, `src/uiprobe/device/input.py`, `src/uiprobe/device/keys.py`, `src/uiprobe/device/launch.py`, `src/uiprobe/device/sendstate.py`, `src/uiprobe/device/text.py`, `src/uiprobe/device/vibrate.py` |
| above | The crawl, the CLI and the rest. | `src/uiprobe/__init__.py`, `src/uiprobe/also_target.py`, `src/uiprobe/cli/__init__.py`, `src/uiprobe/cli/commands.py`, `src/uiprobe/cli/crawl_dry.py`, `src/uiprobe/cli/crawl_press.py`, `src/uiprobe/cli/diagnose.py`, `src/uiprobe/cli/output.py`, `src/uiprobe/cli/parser.py`, `src/uiprobe/cli/tree.py`, `src/uiprobe/cli/tree_html.py`, `src/uiprobe/cli/tree_texts.py`, `src/uiprobe/crawl/__init__.py`, `src/uiprobe/crawl/actions.py`, `src/uiprobe/crawl/engine.py`, `src/uiprobe/crawl/prints.py`, `src/uiprobe/crawl/rowpart.py`, `src/uiprobe/crawl_driver/__init__.py`, `src/uiprobe/crawl_driver/constants.py`, `src/uiprobe/crawl_driver/driver.py`, `src/uiprobe/crawl_driver/gate.py`, `src/uiprobe/crawl_driver/helpers.py`, `src/uiprobe/crawl_driver/loop.py`, `src/uiprobe/crawl_driver/observe.py`, `src/uiprobe/crawl_driver/person.py`, `src/uiprobe/crawl_driver/run.py`, `src/uiprobe/crawl_driver/send.py`, `src/uiprobe/crawl_driver/state.py`, `src/uiprobe/crawl_preview.py`, `src/uiprobe/crawl_tree.py`, `src/uiprobe/desktop.py`, `src/uiprobe/device/__init__.py`, `src/uiprobe/guards/__init__.py`, `src/uiprobe/guards/constants.py`, `src/uiprobe/guards/judge.py`, `src/uiprobe/guards/matching.py`, `src/uiprobe/guards/policy.py`, `src/uiprobe/guards/scroll.py`, `src/uiprobe/guards/switchrows.py`, `src/uiprobe/guards/tree.py`, `src/uiprobe/guards/words.py`, `src/uiprobe/htmlfile.py`, `src/uiprobe/runlog.py`, `src/uiprobe/settings.py` |

Until the later change that stops `uiprobe.Device` from importing `stateset` and `uidrive`, `uiprobe` and each of those two import each other, so importing them from two threads at the same moment can deadlock; import `uiprobe` first.

`Device` is `_ReadDevice` plus the send mixins. `_ReadDevice` is private. It is the pin plus the read mixins. Its public methods send reads only: no input, no app start or stop, no clipboard change and no vibration. Its private transport can still carry any command.

The public CLI and Python API are unchanged by the layers.

## File access in the tests

The offline test guard is a review aid, not a defense against deliberate evasion (its known limits are listed in `tests/test_offline_guard.py`). It flags every reference in `src/uiprobe` to a name that can open or change a file, except the call sites on its allowlist. It approves `tomllib` as an import in every module, like `json` and `re`, because it only parses text it is given, and it allows two file calls, in `settings.py` only: the create-only `open(path, "x", ...)` and the one read-only `os.open(path, _READ_FLAGS)` of the reader. The flags are a module constant that the guard checks by AST (only `O_RDONLY`, `O_NONBLOCK`, `O_CLOEXEC`, `O_NOCTTY`, `O_BINARY` and `O_NOINHERIT`, combined with `|`) and at runtime (none of `O_WRONLY`, `O_RDWR`, `O_CREAT`, `O_TRUNC`, `O_APPEND`, `O_EXCL`, `O_TEMPORARY`).
