# uiprobe

[![ci](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml) [![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![python](https://img.shields.io/badge/python-3.12%2B-blue)](#requirements)

uiprobe reads the screen of an Android app. It runs `uiautomator dump` on a device or emulator through `adb`, parses the XML, and gives you the result as a Python object, as JSON, or as an indented text tree; it also takes screenshots and finds elements. uiprobe only reads: it sends no input to the app. It is a command (`uiprobe`: [commands](docs/commands.md)) and a Python library ([Python guide](docs/python.md)).

Three tools that change the device are built on it and are distributions of their own. They are not installed with uiprobe: install each from its own repository.

- [`stateset`](https://github.com/NekoBend/stateset) (`launch`, `vibrate`) starts and stops apps and makes the device vibrate.
- [`uidrive`](https://github.com/NekoBend/uidrive) (`tap`, `swipe`, `key`, `type`) sends input: taps, swipes, keys and text.
- [`uicrawl`](https://github.com/NekoBend/uicrawl) (`crawl`, `init`, `tree`) is a crawler. It previews what a crawl of an app would press, presses for real when you ask, and shows a run as a tree.

uiprobe uses one more package, a distribution of its own that is installed with it: [`adbwire`](https://github.com/NekoBend/adbwire) (the adb transport and the device pin). `uiprobe tap` and the other commands that moved to another tool print where they went (`uiprobe: error: "uiprobe tap" moved to "uidrive tap"`) and exit with 2, until the first release.

## Status

uiprobe is alpha software: the command line, the JSON formats and the Python API may change in any later version. This is a development snapshot, version 0.1.0a1.dev0; no alpha is tagged yet.

The tools have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently.

## Safety

- `uiprobe` reads only, but for one temporary file on the device in each dump of the screen (`dump`, `find`, `Device.dump`), which it tries to remove ([details](docs/network.md)). The tools built on it change the device: `stateset` starts and stops apps and makes the device vibrate ([safety notes of stateset](https://github.com/NekoBend/stateset/blob/main/docs/safety.md)). `uidrive` and `uicrawl` send real input, in any app, also to a button called "Delete" or "Buy": read the [safety notes of uidrive](https://github.com/NekoBend/uidrive/blob/main/docs/safety.md) and the documentation of [uicrawl](https://github.com/NekoBend/uicrawl) before you use them.
- Use an emulator, or a test device with test accounts. Do not run the tools on a phone that holds your own accounts, payment methods or messages.
- Every tool uses the device given with `-s`, else the one named in `ANDROID_SERIAL`, else the only ready device. Run `uiprobe devices` first.
- Automating an app you do not own may break its terms of service. Read them first, and prefer your own builds and test environments.
- A dump holds the text on the screen, which may include personal data. Check saved screens before you share them, including in an issue.

More in [docs/safety.md](docs/safety.md).

## Requirements

- Python 3.12 or newer.
- `adb` from the Android SDK Platform-Tools, and a device or emulator that adb can see.
- One Python dependency, [adbwire](https://github.com/NekoBend/adbwire), which itself uses only the standard library. It is fetched from GitHub, with `git`, when uiprobe is installed.

CI tests uiprobe on Linux and Windows with Python 3.12, 3.13 and 3.14. The tests that run a fake adb shell script are skipped on Windows, so on Windows no test runs `adb start-server` as a real program. macOS is not tested in CI yet.

## Installation

From the GitHub repository:

```sh
pip install git+https://github.com/NekoBend/uiprobe.git
```

or, to install the command `uiprobe` in an environment of its own:

```sh
uv tool install git+https://github.com/NekoBend/uiprobe.git
```

### Upgrading from an older version

Older versions of uiprobe contained some of the packages `adbwire`, `adbguest`, `stateset`, `uidrive` and `uicrawl`. Each is a distribution of its own now. The safe way is the same for every old version:

1. Uninstall the old uiprobe first: `pip uninstall uiprobe` or `uv tool uninstall uiprobe`.
2. Install uiprobe again. That installs adbwire too; adbguest is no longer installed with it.
3. Install the other tools that you use from their own repositories ([stateset](https://github.com/NekoBend/stateset), [uidrive](https://github.com/NekoBend/uidrive), [uicrawl](https://github.com/NekoBend/uicrawl)). Their commands do not come with uiprobe any more.

Without step 1, `pip install --upgrade` can report success and leave the old uiprobe in place, because the snapshots before the first release share one version number.

### When packages were mixed

A package that is installed beside an old uiprobe that contains it shares its files with it. Removing or reinstalling that uiprobe then takes the files of the other package away: a command is missing or fails, for example with `No module named 'adbwire'`, and `pip check` finds nothing wrong. The simplest repair is a new virtual environment. To repair the old one, uninstall uiprobe and every one of the five packages that is installed (`pip uninstall uiprobe adbwire adbguest stateset uidrive uicrawl`; names that are not installed are skipped), and install what you need again.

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
```

Add `--json` to get JSON instead of text (`uiprobe dump --json`), or `--brief` for a short text view with only the elements that have a label or a `[tap]` or `[scroll]` mark (see [Dumping a screen](docs/commands.md#dumping-a-screen)).

## Commands

| Command | What it does | Details |
| --- | --- | --- |
| `devices` | Lists the devices the adb server knows. | [Listing devices](docs/commands.md#listing-devices) |
| `dump` | Prints the screen showing now as a tree, or as JSON. | [Dumping a screen](docs/commands.md#dumping-a-screen) |
| `screenshot` | Saves a screenshot as a new PNG file. | [Taking a screenshot](docs/commands.md#taking-a-screenshot) |
| `find` | Lists the visible elements that match all of the given `--text`, `--id` and `--desc`. | [Finding elements](docs/commands.md#finding-elements) |
| `diagnose tap-window` | Tells why the tap window check of `uicrawl` cannot read a device, in a report with no device values; presses nothing. | [Diagnosing the tap window check](docs/commands.md#diagnosing-the-tap-window-check) |

Options and environment variables, shared by every tool: [Options](docs/commands.md#options), [Environment variables](docs/commands.md#environment-variables). JSON shapes and exit codes: [docs/output.md](docs/output.md).

## Python

```python
from uiprobe import Device

device = Device()  # or Device("emulator-5554")
screen = device.dump()
login = screen.find_one(resource_id="login")  # exactly one match, or an error
print(login.text, screen.tap_point(login))
```

`uiprobe.Device` reads only; [`stateset.Device`](https://github.com/NekoBend/stateset/blob/main/docs/python.md) adds the app start and stop and the vibration, and [`uidrive.Device`](https://github.com/NekoBend/uidrive/blob/main/docs/python.md) the input, each in its own distribution. More in the [Python API guide](docs/python.md), with a table of the names that moved.

## Network and privacy

uiprobe connects only to the adb server, which is on `127.0.0.1:5037` unless you choose another address. It makes no other network connection and no DNS lookup. Details, including how the adb server is started and how to stop it sending mDNS queries: [docs/network.md](docs/network.md).

## Documentation

- [docs/scope.md](docs/scope.md): what uiprobe 0.1 does and does not do.
- [docs/commands.md](docs/commands.md): the commands of uiprobe, and the options and environment variables that every tool shares.
- [stateset](https://github.com/NekoBend/stateset), [uidrive](https://github.com/NekoBend/uidrive) and [uicrawl](https://github.com/NekoBend/uicrawl): the tools built on uiprobe.
- [docs/safety.md](docs/safety.md): detailed safety notes, and what a read sends.
- [docs/output.md](docs/output.md): JSON formats and exit codes of every tool.
- [docs/python.md](docs/python.md): the Python API of uiprobe, and the old names.
- [docs/network.md](docs/network.md): network and privacy details.
- [docs/development.md](docs/development.md): running the checks and tests, and the layers.

## Contributing

Issues are welcome. Report a suspected vulnerability privately instead, as [SECURITY.md](SECURITY.md) describes. While uiprobe is alpha, pull requests are not accepted yet.

## License

MIT. See [LICENSE](LICENSE).
