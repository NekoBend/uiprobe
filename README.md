# uiprobe

[![ci](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml) [![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![python](https://img.shields.io/badge/python-3.12%2B-blue)](#requirements)

uiprobe reads the screen of an Android app. It runs `uiautomator dump` on a device or emulator through `adb`, parses the XML, and gives you the result as a Python object, as JSON, or as an indented text tree; it also takes screenshots and finds elements. uiprobe only reads: it sends no input to the app.

The same distribution holds the tools built on it, each with its own command and Python package:

| Tool | What it does | Commands | Docs |
| --- | --- | --- | --- |
| `uiprobe` | Reads the screen and the device. | `devices`, `dump`, `find`, `screenshot`, `diagnose` | [Commands](docs/commands.md), [Python](docs/python.md) |
| `uidrive` | Sends input: taps, swipes, keys and text. | `tap`, `swipe`, `key`, `type` | [uidrive](docs/uidrive/README.md) |
| `stateset` | Changes the device's state: starts an app, makes the device vibrate. | `launch`, `vibrate` | [stateset](docs/stateset/README.md) |
| `uicrawl` | Crawls an app: previews what it would press, presses for real with `--press`, shows a run as a tree. | `crawl`, `init`, `tree` | [uicrawl](docs/uicrawl/README.md) |

The tools use two more packages, each a distribution of its own that is installed with uiprobe: [`adbwire`](https://github.com/NekoBend/adbwire) (the adb transport and the device pin) and [`adbguest`](https://github.com/NekoBend/adbguest) (the helper that `uidrive type --via clipboard` places on a device). `uiprobe tap` and the other commands that moved to another tool print where they went (`uiprobe: error: "uiprobe tap" moved to "uidrive tap"`) and exit with 2, until the first release.

## Status

uiprobe is alpha software: the command line, the JSON formats and the Python API may change in any later version. This is a development snapshot, version 0.1.0a1.dev0; no alpha is tagged yet.

By default `uicrawl crawl` previews: it shows what a crawl would press on the screen showing now and presses nothing. `uicrawl crawl PACKAGE --press --out DIR` crawls for real, and so does `uicrawl crawl PACKAGE --out DIR` when the settings file says `press = true` (with `runs_dir` in the file, `--out DIR` can be left out): it presses on an emulator only (unless `--allow-real-device` is given, on every run), force-stops the app and then starts it (with `--no-restart`, only the start), losing what it had not saved, scrolls no list unless asked (`[rules] scroll_lists = true` or `--scroll`: a mouse wheel turn, one way only, never a swipe, and only where the device's `input` lists it, to reach the rows below the fold; an app's own view can react to the wheel, see [Safety](docs/safety.md#a-wheel-scroll-from-the-crawl)), stops at the settings file's `[limits]` (300 sent actions and 30 minutes in the file `uicrawl init` writes) unless told otherwise, taps at most `[limits] depth` screens deep on one path (5 in that file), and records every step in a new folder. Other ways of operating the app are planned. The guards have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently.

## Safety

- `uiprobe` reads only. The other tools change the device: `uidrive tap`, `swipe` and `key` send real input to whatever screen is showing, in any app, and press what you name, even a button called "Delete" or "Buy"; `uidrive type` sends text to whatever field has focus; `stateset launch` starts an app and `stateset vibrate` makes the device vibrate; `uicrawl crawl --press` presses on its own (see [uicrawl](docs/uicrawl/README.md)).
- Use an emulator, or a test device with test accounts. Do not run the tools on a phone that holds your own accounts, payment methods or messages.
- Every tool uses the device given with `-s`, else the one named in `ANDROID_SERIAL`, else the only ready device. Run `uiprobe devices` first.
- Automating an app you do not own may break its terms of service. Read them first, and prefer your own builds and test environments.
- A dump holds the text on the screen, which may include personal data. Check saved screens before you share them, including in an issue.

More in [docs/safety.md](docs/safety.md).

## Requirements

- Python 3.12 or newer.
- `adb` from the Android SDK Platform-Tools, and a device or emulator that adb can see.
- Two Python dependencies, [adbguest](https://github.com/NekoBend/adbguest) and [adbwire](https://github.com/NekoBend/adbwire), which themselves use only the standard library. They are fetched from GitHub, with `git`, when uiprobe is installed.

CI tests uiprobe on Linux and Windows with Python 3.12, 3.13 and 3.14. The tests that run a fake adb shell script are skipped on Windows, so on Windows no test runs `adb start-server` as a real program. macOS is not tested in CI yet.

## Installation

From the GitHub repository:

```sh
pip install git+https://github.com/NekoBend/uiprobe.git
```

or, to install the commands (`uiprobe`, `uidrive`, `stateset`, `uicrawl`) in their own environment:

```sh
uv tool install git+https://github.com/NekoBend/uiprobe.git
```

To upgrade from a version that contains the files of adbwire or adbguest, that is, one that does not install both as packages of their own, uninstall uiprobe first (`pip uninstall uiprobe` or `uv tool uninstall uiprobe`), then install it again. Without the uninstall, `pip install --upgrade` reports success but leaves the old uiprobe in place, and reinstalling uiprobe later, forced or after an uninstall, takes the files of adbwire and adbguest away, as far as the old version contained them. Without adbwire's files every command fails with `No module named 'adbwire'`; when only adbguest's are gone, `uidrive` and `uicrawl` fail with `No module named 'adbguest'`. `pip check` finds nothing wrong in either case. To repair such an environment, uninstall all three packages (`pip uninstall uiprobe adbwire adbguest`) and install uiprobe again.

## Quick start

```console
$ uiprobe devices
SERIAL            STATE         MODEL
emulator-5554     device        sdk_gphone64_x86_64
0123456789ABCDEF  unauthorized
$ uiprobe -s emulator-5554 dump
com.example.shop/.LoginActivity  (s-23512491bbaf)
e1 FrameLayout
├ e2 TextView "ようこそ"
├ e3 EditText id=email hint="メールアドレス" [tap]
└ e4 Button "ログイン" id=login [tap] [disabled]
  └ e5 ImageView id=icon desc="lock"
$ uiprobe find --text "ログイン"
1 element matches  (s-23512491bbaf)
e4 Button "ログイン" id=login [tap] [disabled] center=540,1860
$ uidrive -s emulator-5554 tap --id email
tapped e3 EditText id=email hint="メールアドレス" [tap] at 540,660
```

Add `--json` to get JSON instead of text (`uiprobe dump --json`), or `--brief` for a short text view with only the elements that have a label or a `[tap]` or `[scroll]` mark (see [Dumping a screen](docs/commands.md#dumping-a-screen)).

## Commands

| Command | What it does | Details |
| --- | --- | --- |
| `devices` | Lists the devices the adb server knows. | [Listing devices](docs/commands.md#listing-devices) |
| `dump` | Prints the screen showing now as a tree, or as JSON. | [Dumping a screen](docs/commands.md#dumping-a-screen) |
| `screenshot` | Saves a screenshot as a new PNG file. | [Taking a screenshot](docs/commands.md#taking-a-screenshot) |
| `find` | Lists the visible elements that match all of the given `--text`, `--id` and `--desc`. | [Finding elements](docs/commands.md#finding-elements) |
| `diagnose tap-window` | Tells why the crawl's tap window check cannot read a device, in a report with no device values; presses nothing. | [Diagnosing the tap window check](docs/commands.md#diagnosing-the-tap-window-check) |

The commands of the other tools are listed in their READMEs. Options and environment variables, shared by every tool: [Options](docs/commands.md#options), [Environment variables](docs/commands.md#environment-variables). JSON shapes and exit codes: [docs/output.md](docs/output.md).

## Python

```python
from uiprobe import Device

device = Device()  # or Device("emulator-5554")
screen = device.dump()
login = screen.find_one(resource_id="login")  # exactly one match, or an error
print(login.text, screen.tap_point(login))
```

`uiprobe.Device` reads only; `uidrive.Device` adds the input, `stateset.Device` the app start and stop and the vibration, and `uicrawl.Device` both. More in the [Python API guide](docs/python.md), with a table of the names that moved.

## Network and privacy

The tools connect only to the adb server, which is on `127.0.0.1:5037` unless you choose another address. They make no other network connection and no DNS lookup. Details, including how the adb server is started and how to stop it sending mDNS queries: [docs/network.md](docs/network.md).

## Documentation

- [docs/scope.md](docs/scope.md): what uiprobe 0.1 and its tools do and do not do.
- [docs/commands.md](docs/commands.md): the commands of uiprobe, the options and the environment variables of every tool.
- [docs/uidrive/README.md](docs/uidrive/README.md), [docs/stateset/README.md](docs/stateset/README.md), [docs/uicrawl/README.md](docs/uicrawl/README.md): the other tools.
- [docs/settings.md](docs/settings.md): the settings file `uiprobe.toml`, which `uicrawl` writes and reads and `uidrive key` reads.
- [docs/safety.md](docs/safety.md): detailed safety notes, and what each tool sends.
- [docs/output.md](docs/output.md): JSON formats and exit codes.
- [docs/python.md](docs/python.md): the Python API of uiprobe, and the old names.
- [docs/network.md](docs/network.md): network and privacy details.
- [docs/development.md](docs/development.md): running the checks and tests, and the layers.

## Contributing

Issues are welcome. Report a suspected vulnerability privately instead, as [SECURITY.md](SECURITY.md) describes. While uiprobe is alpha, pull requests are not accepted yet.

## License

MIT. See [LICENSE](LICENSE).
